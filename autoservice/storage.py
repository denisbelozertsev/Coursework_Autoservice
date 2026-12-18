from contextlib import contextmanager
from datetime import datetime
import hashlib
import hmac
from pathlib import Path
import secrets
import sqlite3


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310000)
    return salt + ":" + digest.hex()


def check_password(password, encoded):
    salt, expected = encoded.split(":")
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310000)
    return hmac.compare_digest(actual.hex(), expected)


class Database:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            yield con
        finally:
            con.close()

    @contextmanager
    def write(self):
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
            except BaseException:
                con.rollback()
                raise
            else:
                con.commit()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as con:
            con.execute("PRAGMA journal_mode = WAL")
            con.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        with self.write() as con:
            if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                return
            for name, login, role, specialty in [
                ("Иван Петров", "client", "customer", None),
                ("Алексей Соколов", "master", "mechanic", "Техническое обслуживание"),
                ("Сергей Орлов", "diagnost", "mechanic", "Диагностика"),
                ("Мария Волкова", "admin", "admin", None),
            ]:
                con.execute(
                    "INSERT INTO users(name,login,password_hash,role,specialty) VALUES (?,?,?,?,?)",
                    (name, login, password_hash("AutoDemo26!"), role, specialty),
                )
            con.executemany(
                "INSERT INTO bays(name) VALUES (?)",
                [("Бокс 01",), ("Бокс 02",), ("Бокс 03",)],
            )
            con.executemany(
                "INSERT INTO services(name,description,specialty,price) VALUES (?,?,?,?)",
                [
                    ("Замена моторного масла", "Замена масла и проверка уровня после запуска.",
                     "Техническое обслуживание", 50000),
                    ("Замена тормозных колодок", "Работы по замене колодок на одной оси.",
                     "Техническое обслуживание", 240000),
                    ("Замена воздушного фильтра", "Установка фильтра и проверка корпуса.",
                     "Техническое обслуживание", 75000),
                    ("Компьютерная диагностика", "Считывание кодов ошибок и проверка параметров.",
                     "Диагностика", 150000),
                    ("Диагностика подвески", "Осмотр узлов, проверка люфтов и креплений.",
                     "Диагностика", 110000),
                ],
            )
            customer = con.execute("SELECT id FROM users WHERE login='client'").fetchone()[0]
            v = con.execute("INSERT INTO vehicles(customer_id,vin,model) VALUES (?,?,?)",
                            (customer, "XTA210990Y1234567", "Lada 21099")).lastrowid
            old = con.execute(
                "INSERT INTO orders(vehicle_id,comment,status,created_at,request_key,started_at,ready_at,paid_at,issued_at) "
                "VALUES (?,?,'closed',?,?,?,?,?,?)",
                (v, "Учебный пример заказ-наряда", now(), "seed-closed", now(), now(), now(), now()),
            ).lastrowid
            con.executemany(
                "INSERT INTO order_items(order_id,service_id,kind,name,quantity,price) VALUES (?,?,?,?,?,?)",
                [(old, 1, "work", "Замена моторного масла", 1, 50000),
                 (old, None, "material", "Масло 5W-40, синтетика, API SN", 1, 250000)],
            )
            admin = con.execute("SELECT id FROM users WHERE login='admin'").fetchone()[0]
            con.execute("INSERT INTO order_events(order_id,actor_id,description,at) VALUES (?,?,?,?)",
                        (old, admin, "Учебный пример. Оплата и выдача зафиксированы", now()))
