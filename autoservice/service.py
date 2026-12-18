from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import re
import secrets
import time

from .storage import check_password, now, password_hash

STATUSES = {
    "accepted": "Принят", "working": "В работе", "ready": "Выполнен", "closed": "Закрыт",
}
SPECIALTIES = ("Техническое обслуживание", "Диагностика", "Все работы")
VIN_PATTERN = re.compile(r"[A-HJ-NPR-Z0-9]{17}\Z")
LOGIN = re.compile(r"[a-zA-Z0-9_.-]{3,32}\Z")
KEY = re.compile(r"[a-zA-Z0-9_-]{16,80}\Z")

ORDER_VIEW = """
    SELECT o.*, v.vin, v.model, v.customer_id, u.name AS customer,
           b.starts_at, b.ends_at, b.mechanic_id, b.bay_id, m.name AS mechanic,
           z.name AS bay,
           COALESCE((SELECT SUM(i.quantity*i.price) FROM order_items i WHERE i.order_id=o.id),0) AS total
    FROM orders o
    JOIN vehicles v ON v.id=o.vehicle_id
    JOIN users u ON u.id=v.customer_id
    LEFT JOIN bookings b ON b.order_id=o.id
    LEFT JOIN users m ON m.id=b.mechanic_id
    LEFT JOIN bays z ON z.id=b.bay_id
"""


class RuleError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require_role(actor, *roles):
    if actor is None or actor["role"] not in roles:
        raise RuleError("У этой учётной записи нет прав на операцию.", 403)


def clean(value, label, limit, required=True):
    text = value.strip()
    if (required and not text) or len(text) > limit:
        raise RuleError(f"Проверьте поле «{label}». Допустимо до {limit} символов.")
    return text


def parse_quantity(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise RuleError("Укажите количество целым числом.") from None
    if not 1 <= n <= 1000:
        raise RuleError("Количество должно быть от 1 до 1000.")
    return n


def parse_price(value):
    v = value.strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", v):
        raise RuleError("Укажите цену в рублях с точностью до копеек.")
    try:
        amount = int(Decimal(v) * 100)
    except (InvalidOperation, ValueError):
        raise RuleError("Проверьте цену позиции.") from None
    if amount <= 0:
        raise RuleError("Цена должна быть больше нуля.")
    return amount


def slot(value):
    try:
        parsed = datetime.strptime(value.replace("T", " "), "%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        raise RuleError("Укажите дату и время начала и окончания.") from None
    return parsed.strftime("%Y-%m-%d %H:%M")


class Workshop:
    def __init__(self, db):
        self.db = db

    def lookup(self, login):
        with self.db.connection() as con:
            return con.execute("SELECT * FROM users WHERE login=? AND active=1",
                               (login.strip().lower(),)).fetchone()

    def authenticate(self, login, password):
        user = self.lookup(login)
        if not user or len(password) > 128 or not check_password(password, user["password_hash"]):
            raise RuleError("Неверный логин или пароль.", 401)
        return user

    def register(self, name, login, password):
        name = clean(name, "Имя", 80)
        login = login.strip().lower()
        if not LOGIN.fullmatch(login):
            raise RuleError("Логин должен содержать 3–32 латинских символа, цифры, точку, дефис или подчёркивание.")
        if not 8 <= len(password) <= 128:
            raise RuleError("Пароль должен содержать от 8 до 128 символов.")
        encoded = password_hash(password)
        with self.db.write() as con:
            if con.execute("SELECT 1 FROM users WHERE login=?", (login,)).fetchone():
                raise RuleError("Пользователь с таким логином уже существует.", 409)
            user_id = con.execute(
                "INSERT INTO users(name,login,password_hash,role) VALUES (?,?,?,'customer')",
                (name, login, encoded),
            ).lastrowid
            return con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()

    def session(self, token):
        if not token:
            return None, None
        with self.db.connection() as con:
            s = con.execute("SELECT * FROM sessions WHERE token=? AND expires_at>?",
                            (token, int(time.time()))).fetchone()
            user = None
            if s and s["user_id"] is not None:
                user = con.execute("SELECT * FROM users WHERE id=? AND active=1", (s["user_id"],)).fetchone()
                if user is None:
                    return None, None
            return s, user

    def new_session(self, user=None, previous=None):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        until = int(time.time()) + 43200
        with self.db.write() as con:
            con.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
            if previous:
                con.execute("DELETE FROM sessions WHERE token=?", (previous,))
            con.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                        (token, csrf, user["id"] if user else None, until))
        return token

    def catalog(self, all_services=False):
        with self.db.connection() as con:
            return con.execute(
                "SELECT * FROM services " + ("" if all_services else "WHERE active=1 ") + "ORDER BY id"
            ).fetchall()

    def resources(self):
        with self.db.connection() as con:
            mechanics = con.execute("SELECT id,name,specialty,active FROM users WHERE role='mechanic' ORDER BY id").fetchall()
            bays = con.execute("SELECT * FROM bays ORDER BY id").fetchall()
        return mechanics, bays

    def catalog_create(self, actor, name, description, specialty, price):
        require_role(actor, "admin")
        name = clean(name, "Название", 100)
        description = clean(description, "Описание", 300)
        if specialty not in SPECIALTIES[:2]:
            raise RuleError("Выберите раздел каталога.")
        amount = parse_price(price)
        with self.db.write() as con:
            if con.execute("SELECT 1 FROM services WHERE name=?", (name,)).fetchone():
                raise RuleError("Услуга с таким названием уже существует.", 409)
            con.execute("INSERT INTO services(name,description,specialty,price) VALUES (?,?,?,?)",
                        (name,description,specialty,amount))

    def catalog_toggle(self, actor, service_id):
        require_role(actor, "admin")
        with self.db.write() as con:
            result=con.execute("UPDATE services SET active=1-active WHERE id=?", (service_id,))
            if result.rowcount != 1:
                raise RuleError("Услуга не найдена.", 404)

    def list_orders(self, actor, status=None):
        require_role(actor, "customer", "mechanic", "admin")
        checks, args = [], []
        if actor["role"] == "customer":
            checks.append("v.customer_id=?")
            args.append(actor["id"])
        elif actor["role"] == "mechanic":
            checks.append("b.mechanic_id=?")
            args.append(actor["id"])
        if status:
            if status not in STATUSES:
                raise RuleError("Указан неизвестный статус.")
            checks.append("o.status=?")
            args.append(status)
        cond = " WHERE " + " AND ".join(checks) if checks else ""
        with self.db.connection() as con:
            return con.execute(ORDER_VIEW + cond + " ORDER BY o.id DESC", args).fetchall()

    def _get(self, con, order_id, actor):
        require_role(actor, "customer", "mechanic", "admin")
        order = con.execute(ORDER_VIEW+" WHERE o.id=?", (order_id,)).fetchone()
        if not order:
            raise RuleError("Заказ не найден.", 404)
        if ((actor["role"] == "customer" and order["customer_id"] != actor["id"])
                or (actor["role"] == "mechanic" and order["mechanic_id"] != actor["id"])):
            raise RuleError("Заказ не найден.", 404)
        return order

    def detail(self, order_id, actor):
        with self.db.connection() as con:
            order = self._get(con, order_id, actor)
            items = con.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
            events = con.execute(
                "SELECT e.*,u.name AS actor FROM order_events e JOIN users u ON u.id=e.actor_id "
                "WHERE e.order_id=? ORDER BY e.id DESC", (order_id,),
            ).fetchall()
            return order, items, events

    @staticmethod
    def event(con, order_id, actor_id, description):
        con.execute("INSERT INTO order_events(order_id,actor_id,description,at) VALUES (?,?,?,?)",
                    (order_id, actor_id, description, now()))

    def create_order(self, actor, vin, model, comment, service_ids, request_key):
        require_role(actor, "customer")
        if not KEY.fullmatch(request_key):
            raise RuleError("Срок действия формы истёк. Откройте каталог заново.")
        vin = vin.strip().upper()
        if not VIN_PATTERN.fullmatch(vin):
            raise RuleError("Введите VIN из 17 латинских букв и цифр. I, O и Q в VIN не используются.")
        model = clean(model, "Марка и модель", 80)
        comment = clean(comment, "Комментарий", 400, required=False)
        try:
            ids = sorted({int(i) for i in service_ids})
        except ValueError:
            raise RuleError("Проверьте список услуг.") from None
        if not 1 <= len(ids) <= 20:
            raise RuleError("Выберите от 1 до 20 услуг.")
        with self.db.write() as con:
            existing = con.execute(
                "SELECT o.id,v.customer_id FROM orders o JOIN vehicles v ON v.id=o.vehicle_id WHERE request_key=?",
                (request_key,),
            ).fetchone()
            if existing:
                if existing["customer_id"] != actor["id"]:
                    raise RuleError("Срок действия формы истёк.", 409)
                return existing["id"]
            placeholders = ",".join("?" for _ in ids)
            services = con.execute(
                f"SELECT * FROM services WHERE active=1 AND id IN ({placeholders}) ORDER BY id", ids,
            ).fetchall()
            if len(services) != len(ids):
                raise RuleError("Состав каталога изменился. Заново выберите доступные услуги.", 409)
            vehicle = con.execute(
                "SELECT id,model FROM vehicles WHERE customer_id=? AND vin=?", (actor["id"], vin),
            ).fetchone()
            if vehicle:
                vehicle_id = vehicle["id"]
                if model.casefold() != vehicle["model"].casefold():
                    raise RuleError(f"Для этого VIN зарегистрирован автомобиль «{vehicle['model']}».")
            else:
                vehicle_id = con.execute("INSERT INTO vehicles(customer_id,vin,model) VALUES (?,?,?)",
                                         (actor["id"], vin, model)).lastrowid
            order_id = con.execute(
                "INSERT INTO orders(vehicle_id,comment,created_at,request_key) VALUES (?,?,?,?)",
                (vehicle_id, comment, now(), request_key),
            ).lastrowid
            con.executemany(
                "INSERT INTO order_items(order_id,service_id,kind,name,quantity,price) VALUES (?,?,'work',?,1,?)",
                [(order_id,s["id"],s["name"],s["price"]) for s in services],
            )
            self.event(con, order_id, actor["id"], "Онлайн-заказ зарегистрирован")
            return order_id

    def assign(self, actor, order_id, mechanic_id, bay_id, begins, ends):
        require_role(actor, "admin")
        starts_at, ends_at = slot(begins), slot(ends)
        start_dt = datetime.fromisoformat(starts_at)
        end_dt = datetime.fromisoformat(ends_at)
        if not start_dt < end_dt <= start_dt + timedelta(days=7):
            raise RuleError("Выберите интервал от одной минуты до семи суток.")
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != "accepted":
                raise RuleError("Назначение доступно для заказа в статусе «Принят».", 409)
            worker = con.execute(
                "SELECT * FROM users WHERE id=? AND role='mechanic' AND active=1", (mechanic_id,),
            ).fetchone()
            bay = con.execute("SELECT id FROM bays WHERE id=? AND active=1", (bay_id,)).fetchone()
            if not worker or not bay:
                raise RuleError("Выберите доступного мастера и действующий бокс.")
            specialties = con.execute(
                "SELECT DISTINCT s.specialty FROM order_items i JOIN services s ON s.id=i.service_id WHERE order_id=?",
                (order_id,),
            ).fetchall()
            if worker["specialty"] != "Все работы" and any(x[0] != worker["specialty"] for x in specialties):
                raise RuleError("Специализация мастера должна соответствовать услугам заказа.", 409)
            conflict = con.execute(
                "SELECT bay_id,mechanic_id FROM bookings WHERE order_id<>? "
                "AND starts_at<? AND ends_at>? AND (bay_id=? OR mechanic_id=?) LIMIT 1",
                (order_id, ends_at, starts_at, bay_id, mechanic_id),
            ).fetchone()
            if conflict:
                resource = "Бокс" if conflict["bay_id"] == bay_id else "Мастер"
                raise RuleError(f"{resource} уже занят на выбранное время.", 409)
            con.execute(
                "INSERT INTO bookings VALUES (?,?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET "
                "mechanic_id=excluded.mechanic_id,bay_id=excluded.bay_id,starts_at=excluded.starts_at,ends_at=excluded.ends_at",
                (order_id, mechanic_id, bay_id, starts_at, ends_at),
            )
            self.event(con, order_id, actor["id"], "Мастер и бокс назначены")

    def set_work_state(self, actor, order_id, target):
        require_role(actor, "mechanic")
        transitions = {
            "working": ("accepted", "started_at", "Мастер подтвердил начало работ"),
            "ready": ("working", "ready_at", "Работы завершены, автомобиль готов к выдаче"),
        }
        if target not in transitions:
            raise RuleError("Недопустимое действие.")
        source, timestamp_column, message = transitions[target]
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != source:
                raise RuleError(f"Действие доступно для статуса «{STATUSES[source]}».", 409)
            con.execute(f"UPDATE orders SET status=?, {timestamp_column}=? WHERE id=?",
                        (target, now(), order_id))
            self.event(con, order_id, actor["id"], message)

    def add_item(self, actor, order_id, kind, name, quantity, price):
        require_role(actor, "mechanic")
        if kind not in ("work", "material"):
            raise RuleError("Укажите вид позиции.")
        name = clean(name, "Наименование", 120)
        n, rub = parse_quantity(quantity), parse_price(price)
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != "working":
                raise RuleError("Добавлять позиции можно во время выполнения работ.", 409)
            con.execute(
                "INSERT INTO order_items(order_id,kind,name,quantity,price) VALUES (?,?,?,?,?)",
                (order_id, kind, name, n, rub),
            )
            self.event(con, order_id, actor["id"], f"Добавлена позиция «{name}»")

    def remove_item(self, actor, order_id, item_id):
        require_role(actor, "mechanic")
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != "working":
                raise RuleError("Изменять состав заказа можно во время выполнения работ.", 409)
            result = con.execute(
                "DELETE FROM order_items WHERE order_id=? AND id=? AND service_id IS NULL",
                (order_id, item_id),
            )
            if result.rowcount != 1:
                raise RuleError("Эта позиция не доступна для удаления.", 409)
            self.event(con, order_id, actor["id"], "Удалена добавленная вручную позиция")

    def confirm_payment(self, actor, order_id):
        require_role(actor, "admin")
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != "ready" or order["paid_at"]:
                raise RuleError("Оплату можно отметить один раз для выполненного заказа.", 409)
            con.execute("UPDATE orders SET paid_at=? WHERE id=?", (now(), order_id))
            self.event(con, order_id, actor["id"], "Администратор подтвердил оплату")

    def issue(self, actor, order_id):
        require_role(actor, "admin")
        with self.db.write() as con:
            order = self._get(con, order_id, actor)
            if order["status"] != "ready" or not order["paid_at"]:
                raise RuleError("Для выдачи нужен выполненный заказ с подтверждённой оплатой.", 409)
            con.execute("UPDATE orders SET status='closed', issued_at=? WHERE id=?", (now(), order_id))
            self.event(con, order_id, actor["id"], "Автомобиль выдан, заказ закрыт")
