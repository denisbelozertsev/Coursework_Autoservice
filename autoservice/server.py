from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
import hmac
import re

from . import views
from .service import RuleError, require_role

WEB = Path(__file__).with_name("web")
ORDER_PATH = re.compile(r"/orders/([0-9]{1,12})(?:/([a-z]+))?\Z")
STATIC = {"/style.css": ("style.css", "text/css"), "/print.js": ("print.js", "text/javascript")}


def handler_for(workshop):
    class Handler(BaseHTTPRequestHandler):
        def send_data(self, body, kind, status=200, headers=()):
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.send_header("Cache-Control", "no-store")
            for name,value in headers:
                self.send_header(name,value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def initialize_context(self):
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie", ""))
            except CookieError:
                cookies.clear()
            raw = cookies.get("autoservice_session")
            self.session, self.user = workshop.session(raw.value if raw else None)
            self.pending_cookie = None
            parsed = urlsplit(self.path)
            self.route = parsed.path
            self.query = parse_qs(parsed.query, max_num_fields=24)
            self.form = {}

        def new_cookie(self, user=None):
            t = workshop.new_session(user, self.session["token"] if self.session else None)
            self.pending_cookie = t
            self.session,self.user = workshop.session(t)

        def cookie_headers(self):
            if not self.pending_cookie:
                return ()
            return (("Set-Cookie", "autoservice_session=" + self.pending_cookie +
                     "; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200"),)

        @property
        def csrf(self):
            return self.session["csrf"] if self.session else ""

        def page(self, title, content, *, message="", status=200):
            body = views.layout(title, content, user=self.user, csrf=self.csrf,
                                message=message, error=status>=400).encode("utf-8")
            self.send_data(body,"text/html",status,self.cookie_headers())

        def redirect(self, path, message=""):
            dest = path + ("?" + urlencode({"ok":message}) if message else "")
            self.send_data(b"","text/plain",303,(("Location",dest),)+self.cookie_headers())

        def first(self, key, default=""):
            return self.form.get(key,[default])[0]

        def number(self, key):
            value=self.first(key)
            if not value.isascii() or not value.isdigit() or not 1 <= len(value) <= 9:
                raise RuleError("Проверьте выбранную запись.")
            return int(value)

        def select_services(self):
            data = self.form.get("services", [])
            if not 1 <= len(data) <= 20:
                raise RuleError("Выберите хотя бы одну услугу в каталоге.")
            visible = {str(row["id"]):row for row in workshop.catalog()}
            if set(data).difference(visible):
                raise RuleError("Состав каталога изменился. Заново выберите услуги.", 409)
            return [visible[k] for k in dict.fromkeys(data)]

        def error(self, message, status):
            if self.route == "/orders/create" and status in (400,409) and self.user:
                try:
                    selected=self.select_services()
                except RuleError:
                    pass
                else:
                    data={k:self.first(k) for k in ("vin","model","comment","request_key")}
                    self.page("Оформление заказа",views.checkout_page(selected,self.csrf,data),message=message,status=status)
                    return
            if self.route in ("/login","/register") and self.session:
                self.page("Учётная запись",views.login_page(self.csrf,self.route=="/register"),message=message,status=status)
                return
            order_match = ORDER_PATH.fullmatch(self.route)
            back = f"/orders/{order_match[1]}" if order_match and self.user and status!=404 else ("/orders" if self.user else "/login")
            if self.route=="/checkout":
                back="/catalog"
            if self.route.startswith("/manage/") and self.user and self.user["role"]=="admin":
                back="/manage"
            self.page("Операция не выполнена",views.top("Автосервис","Операция не выполнена")+
                      f'<p class="actions"><a class="quiet" href="{views.e(back)}">Вернуться</a></p>',message=message,status=status)

        def do_GET(self):
            try:
                self.initialize_context()
            except ValueError:
                self.send_data("Некорректный запрос.".encode(),"text/plain",400)
                return
            if self.route in STATIC:
                name,kind=STATIC[self.route]
                self.send_data((WEB/name).read_bytes(),kind)
                return
            try:
                self.get_page()
            except RuleError as ex:
                self.error(str(ex),ex.status)

        def get_page(self):
            route = self.route
            msg = self.query.get("ok", [""])[0][:160]
            if route == "/":
                self.redirect("/orders" if self.user else "/catalog")
                return
            if route in ("/login","/register"):
                if self.user:
                    self.redirect("/orders")
                    return
                if not self.session:
                    self.new_cookie()
                self.page("Учётная запись",views.login_page(self.csrf,route=="/register"))
                return
            if route=="/catalog":
                if self.user and self.user["role"]!="customer":
                    self.redirect("/orders")
                    return
                self.page("Каталог услуг",views.catalog_page(workshop.catalog(),self.csrf,self.user))
                return
            if not self.user:
                self.redirect("/login")
                return
            if route=="/orders":
                selected=self.query.get("status",[""])[0]
                roster=workshop.list_orders(self.user)
                if selected and selected not in views.STATUSES:
                    raise RuleError("Неизвестный статус заказа.")
                rows=[x for x in roster if not selected or x["status"]==selected]
                self.page("Заказы",views.orders_page(rows,roster,self.user,selected),message=msg)
                return
            if route=="/manage":
                require_role(self.user,"admin")
                self.page("Справочники",views.manage_page(workshop.catalog(True),workshop.resources(),self.csrf),message=msg)
                return
            match = ORDER_PATH.fullmatch(route)
            if match and match[2] in (None,"receipt"):
                order,items,events=workshop.detail(int(match[1]),self.user)
                if match[2]=="receipt":
                    if order["status"]!="closed":
                        raise RuleError("Итоговый заказ-наряд доступен после закрытия заказа.",409)
                    self.page("Заказ-наряд",views.receipt_page(order,items))
                else:
                    role=self.user["role"]
                    resources=workshop.resources() if role=="admin" and order["status"]=="accepted" else None
                    self.page(views.order_number(order["id"]),views.order_page(order,items,events,role,self.csrf,resources),message=msg)
                return
            raise RuleError("Страница не найдена.",404)

        def do_POST(self):
            try:
                self.initialize_context()
            except ValueError:
                self.send_data("Некорректный запрос.".encode(),"text/plain",400)
                return
            try:
                try:
                    length=int(self.headers.get("Content-Length","0"))
                    if not 0 <= length <= 16384:
                        raise ValueError
                    data=self.rfile.read(length).decode()
                    self.form=parse_qs(data,keep_blank_values=True,max_num_fields=40)
                except (UnicodeError,ValueError):
                    raise RuleError("Проверьте данные формы.") from None
                if not self.session or not hmac.compare_digest(self.csrf.encode(),self.first("csrf").encode()):
                    raise RuleError("Срок действия формы истёк. Откройте страницу снова.",403)
                self.post_action()
            except RuleError as ex:
                self.error(str(ex),ex.status)

        def post_action(self):
            route=self.route
            if route=="/login":
                user=workshop.authenticate(self.first("login"),self.first("password"))
                self.new_cookie(user)
                self.redirect("/orders")
                return
            if route=="/register":
                user=workshop.register(self.first("name"),self.first("login"),self.first("password"))
                self.new_cookie(user)
                self.redirect("/catalog")
                return
            if route=="/logout":
                self.new_cookie()
                self.redirect("/login")
                return
            if not self.user:
                raise RuleError("Войдите в систему.",403)
            if route=="/checkout":
                require_role(self.user,"customer")
                self.page("Оформление заказа",views.checkout_page(self.select_services(),self.csrf))
                return
            if route=="/orders/create":
                order_id=workshop.create_order(self.user,self.first("vin"),self.first("model"),self.first("comment"),
                                               self.form.get("services",[]),self.first("request_key"))
                self.redirect(f"/orders/{order_id}","Заказ зарегистрирован.")
                return
            if route=="/manage/services/add":
                workshop.catalog_create(self.user,self.first("name"),self.first("description"),self.first("specialty"),self.first("price"))
                self.redirect("/manage","Услуга добавлена.")
                return
            if route=="/manage/services/toggle":
                workshop.catalog_toggle(self.user,self.number("service"))
                self.redirect("/manage","Видимость услуги изменена.")
                return
            match=ORDER_PATH.fullmatch(route)
            if not match or not match[2]:
                raise RuleError("Действие не найдено.",404)
            order_id,action=int(match[1]),match[2]
            if action=="assign":
                workshop.assign(self.user,order_id,self.number("mechanic"),self.number("bay"),
                                self.first("starts"),self.first("ends"))
                message="Мастер и бокс назначены."
            elif action in ("start","finish"):
                workshop.set_work_state(self.user,order_id,"working" if action=="start" else "ready")
                message="Статус заказа обновлён."
            elif action=="item":
                workshop.add_item(self.user,order_id,self.first("kind"),self.first("name"),self.first("quantity"),self.first("price"))
                message="Позиция добавлена."
            elif action=="remove":
                workshop.remove_item(self.user,order_id,self.number("item"))
                message="Позиция удалена."
            elif action=="pay":
                workshop.confirm_payment(self.user,order_id)
                message="Оплата подтверждена."
            elif action=="issue":
                workshop.issue(self.user,order_id)
                message="Автомобиль выдан, заказ закрыт."
            else:
                raise RuleError("Действие не найдено.",404)
            self.redirect(f"/orders/{order_id}",message)

    return Handler


def serve(workshop, host, port):
    return ThreadingHTTPServer((host,port),handler_for(workshop))
