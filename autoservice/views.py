from datetime import datetime, timedelta
from html import escape
import secrets

from .service import SPECIALTIES, STATUSES

ROLES = {"customer": "Заказчик", "mechanic": "Мастер", "admin": "Администратор"}
KINDS = {"work": "Работа", "material": "Материал"}


def e(value):
    return escape(str(value if value is not None else ""), quote=True)


def money(kopecks):
    whole, frac = divmod(kopecks, 100)
    return f"{whole:,}".replace(",", " ") + (f",{frac:02}" if frac else "") + " ₽"


def order_number(order_id):
    return f"ЗН-{order_id:04d}"


def dt(value):
    if not value:
        return "—"
    return datetime.fromisoformat(value).strftime("%d.%m.%Y, %H:%M")


def hidden(name, value):
    return f'<input type="hidden" name="{e(name)}" value="{e(value)}">'


def field(label, name, *, hint="", value="", kind="text", required=True, extra=""):
    return (f'<label><span>{e(label)}</span><input name="{e(name)}" type="{kind}" '
            f'value="{e(value)}" placeholder="{e(hint)}" {"required" if required else ""} {extra}></label>')


def token(csrf):
    return hidden("csrf", csrf)


def status_pill(status):
    return f'<span class="status {e(status)}"><i></i>{STATUSES[status]}</span>'


def top(tag, title, description=""):
    return (f'<header class="hero"><p class="section-tag">{e(tag)}</p><h1>{e(title)}</h1>'
            f'<p class="hero-text">{e(description)}</p></header>')


def layout(title, content, *, user=None, csrf="", message="", error=False):
    links = '<a href="/catalog">Каталог</a>'
    if user:
        role = user["role"]
        links = '<a href="/orders">Заказы</a>' + ('<a href="/catalog">Каталог</a>' if role == "customer" else '')
        if role == "admin":
            links += '<a href="/manage">Справочники</a>'
        user_area = (
            f'<span class="user"><strong>{e(user["name"])}</strong><small>{ROLES[role]}</small></span>'
            f'<form method="post" action="/logout">{token(csrf)}<button class="quiet" type="submit">Выйти</button></form>'
        )
    else:
        user_area = '<a class="quiet" href="/login">Войти</a>'
    note = f'<div role="{"alert" if error else "status"}" class="notice {"failure" if error else ""}">{e(message)}</div>' if message else ''
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · Автосервис</title><link rel="stylesheet" href="/style.css"></head><body>
<div class="topbar"><div class="bar-inner"><a class="brand" href="/"><span class="brand-mark" aria-hidden="true">АС</span><span>Автосервис<small>Ремонт и ТО автомобилей</small></span></a>
<nav aria-label="Разделы">{links}</nav><div class="user-area">{user_area}</div></div></div>
<main class="shell">{note}{content}</main>
<footer class="footer"><div class="shell">Автосервис · учебная информационная система</div></footer></body></html>"""


def login_page(csrf, register=False):
    if register:
        inputs = field("Имя", "name", extra='maxlength="80" autocomplete="name"')
        heading = "Регистрация заказчика"
        action, label = "/register", "Создать учётную запись"
        extra = '<p class="auth-link">Уже зарегистрированы? <a href="/login">Войти</a></p>'
    else:
        inputs = ""
        heading = "Вход в систему"
        action, label = "/login", "Войти"
        extra = """
        <p class="auth-link">Новый заказчик? <a href="/register">Зарегистрироваться</a></p>
        <section class="demo"><h2>Учебные учётные записи</h2><dl>
        <div><dt>Заказчик</dt><dd><code>client</code></dd></div>
        <div><dt>Мастер</dt><dd><code>master</code></dd></div>
        <div><dt>Администратор</dt><dd><code>admin</code></dd></div></dl>
        <p>Общий пароль <code>AutoDemo26!</code></p></section>"""
    inputs += field("Логин", "login", extra='maxlength="32" autocomplete="username"')
    inputs += field("Пароль", "password", kind="password",
                    extra=f'maxlength="128" autocomplete="{"new-password" if register else "current-password"}"')
    return f"""{top("Учётная запись", heading)}
<section class="panel auth"><form method="post" action="{action}" class="form-stack">{token(csrf)}{inputs}
<button class="primary" type="submit">{label}</button></form>{extra}</section>"""


def catalog_page(services, csrf, actor):
    cards = []
    for row in services:
        checkbox = f'<input type="checkbox" name="services" value="{row["id"]}" aria-label="Выбрать услугу {e(row["name"])}">' if actor else ''
        cards.append(
            f'<label class="service-card"><div class="card-head"><span class="section-tag">{e(row["specialty"])}</span>{checkbox}</div>'
            f'<h2>{e(row["name"])}</h2><p>{e(row["description"])}</p><strong>{money(row["price"])}</strong></label>'
        )
    if not cards:
        cards.append('<p class="empty">В каталоге пока нет доступных услуг.</p>')
    content = top("Запись в автосервис", "Каталог услуг", "Выберите услуги и оформите заявку на ремонт или техническое обслуживание.")
    catalog = '<div class="service-grid">' + "".join(cards) + "</div>"
    if actor:
        return (content + '<form action="/checkout" method="post">' + token(csrf) + catalog
                + '<div class="flow-actions"><button class="primary" type="submit">Перейти в корзину</button></div></form>')
    return content + catalog + '<div class="flow-actions"><a class="primary" href="/login">Войти для оформления</a></div>'


def checkout_page(selected, csrf, values=None):
    data=values or {}
    req = data.get("request_key", "") or secrets.token_urlsafe(24)
    summary = "".join(f'<li><span>{e(s["name"])}</span><strong>{money(s["price"])}</strong></li>' for s in selected)
    memo = e(data.get("comment", ""))
    items = "".join(hidden("services", s["id"]) for s in selected)
    contact = (
        field("VIN автомобиля","vin",hint="XTA210990Y1234567",value=data.get("vin",""),extra='maxlength="17" autocapitalize="characters"')
        +field("Марка и модель","model",hint="Lada 21099",value=data.get("model",""),extra='maxlength="80"')
        +f'<label><span>Комментарий к заказу</span><textarea name="comment" maxlength="400" rows="3">{memo}</textarea></label>'
    )
    return f"""{top("Онлайн-заказ", "Оформление заказа", "Проверьте состав корзины и укажите автомобиль.")}
<div class="split"><section class="panel"><h2>Автомобиль</h2>
<form action="/orders/create" method="post" class="form-stack">{token(csrf)}{hidden("request_key",req)}{items}{contact}
<div class="actions"><button class="primary" type="submit">Оформить заказ</button><a class="quiet" href="/catalog">Вернуться в каталог</a></div>
</form></section><aside class="panel summary"><h2>Корзина</h2><ul>{summary}</ul>
<div class="total"><span>Стоимость выбранных работ</span><strong>{money(sum(s["price"] for s in selected))}</strong></div></aside></div>"""


def orders_page(rows, roster, user, selected=""):
    role=user["role"]
    heading={"customer":"Мои заказы","mechanic":"Заказы мастера","admin":"Заказы автосервиса"}[role]
    description={
        "customer":"Заявки, статусы и заказ-наряды по вашим автомобилям.",
        "mechanic":"Назначенные работы и результаты ремонта.",
        "admin":"Назначение мастеров и боксов, оплата и выдача.",
    }[role]
    stats = "".join(
        f'<a href="/orders?status={name}" class="stat {"chosen" if selected==name else ""}">'
        f'<span>{e(label)}</span><strong>{sum(r["status"]==name for r in roster)}</strong></a>'
        for name,label in STATUSES.items()
    )
    actions='<a class="primary" href="/catalog">Новый заказ</a>' if role=="customer" else ''
    listing = []
    for o in rows:
        placement = f'{e(o["mechanic"])} · {e(o["bay"])}' if o["mechanic"] else 'Ожидает назначения'
        listing.append(
            f'<tr><td><a class="order-link" href="/orders/{o["id"]}">{order_number(o["id"])}</a>'
            f'<small>{dt(o["created_at"])}</small></td><td>{e(o["model"])}<small>{e(o["vin"])}</small></td>'
            f'<td>{status_pill(o["status"])}</td><td>{placement}<small>{dt(o["starts_at"]) if o["mechanic"] else ""}</small></td>'
            f'<td class="numeric">{money(o["total"])}</td></tr>'
        )
    if not listing:
        listing.append('<tr><td colspan="5" class="empty">Здесь пока нет заказов.</td></tr>')
    return f"""{top("Рабочая область",heading,description)}
<div class="stats">{stats}</div><section class="panel"><div class="panel-head"><h2><a href="/orders">Все заказы</a></h2>{actions}</div>
<div class="table-wrap"><table><thead><tr><th>Заказ</th><th>Автомобиль</th><th>Статус</th><th>Назначение</th><th class="numeric">Сумма</th></tr></thead>
<tbody>{''.join(listing)}</tbody></table></div></section>"""


def post_button(order_id, action, label, csrf, css="primary"):
    return (f'<form method="post" action="/orders/{order_id}/{action}">{token(csrf)}'
            f'<button class="{css}" type="submit">{e(label)}</button></form>')


def order_page(o, items, events, role, csrf, resources):
    state = o["status"]
    n = o["id"]
    stages = "".join(f'<li class="{"current" if code == state else ("done" if i < list(STATUSES).index(state) else "")}">{label}</li>'
                     for i,(code,label) in enumerate(STATUSES.items()))
    parts = []
    for i in items:
        remove = ""
        if role=="mechanic" and state=="working" and i["service_id"] is None:
            remove = (f'<form method="post" action="/orders/{n}/remove">{token(csrf)}{hidden("item",i["id"])}'
                      '<button class="inline-button" type="submit">Удалить</button></form>')
        parts.append(f'<tr><td>{e(i["name"])}{remove}</td><td>{KINDS[i["kind"]]}</td><td class="numeric">{i["quantity"]}</td>'
                     f'<td class="numeric">{money(i["price"])}</td><td class="numeric">{money(i["price"]*i["quantity"])}</td></tr>')
    event_list = "".join(f'<li><strong>{e(x["description"])}</strong><small>{dt(x["at"])} · {e(x["actor"])}</small></li>' for x in events)
    layout_head = top("Карточка заказа",order_number(n),o["model"]+" · "+o["vin"])
    extras = ""
    if role=="admin" and state=="accepted":
        mechanics,bays=resources
        worker_options="".join(f'<option value="{x["id"]}" {"selected" if x["id"]==o["mechanic_id"] else ""}>{e(x["name"])} · {e(x["specialty"])}</option>' for x in mechanics if x["active"])
        bay_options="".join(f'<option value="{x["id"]}" {"selected" if x["id"]==o["bay_id"] else ""}>{e(x["name"])}</option>' for x in bays if x["active"])
        day = (datetime.now()+timedelta(days=1)).replace(hour=10,minute=0,second=0,microsecond=0)
        starts = (o["starts_at"] or day.strftime("%Y-%m-%d %H:%M")).replace(" ","T")
        ends = (o["ends_at"] or (day+timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")).replace(" ","T")
        extras=f"""<section class="panel panel-space"><h2>Назначение</h2>
<form action="/orders/{n}/assign" method="post" class="form-grid">{token(csrf)}
<label><span>Мастер</span><select name="mechanic" aria-label="Мастер" required>{worker_options}</select></label>
<label><span>Ремонтный бокс</span><select name="bay" aria-label="Ремонтный бокс" required>{bay_options}</select></label>
{field("Начало работ","starts",kind="datetime-local",value=starts)}
{field("Окончание работ","ends",kind="datetime-local",value=ends)}
<div class="wide"><button class="primary" type="submit">Сохранить назначение</button></div></form></section>"""
    elif role=="mechanic" and state=="accepted":
        extras=f'<section class="panel panel-space"><h2>Начало работ</h2>{post_button(n,"start","Взять в работу",csrf)}</section>'
    elif role=="mechanic" and state=="working":
        extras=f"""<section class="panel panel-space"><h2>Добавить позицию</h2>
<form action="/orders/{n}/item" method="post" class="form-grid">{token(csrf)}
{field("Наименование","name",hint="Масло 5W-40, синтетика, API SN",extra='maxlength="120"')}
<label><span>Вид позиции</span><select name="kind"><option value="material">Материал</option><option value="work">Работа</option></select></label>
{field("Количество","quantity",value="1",kind="number",extra='min="1" max="1000"')}
{field("Цена за единицу, ₽","price",hint="2500",extra='inputmode="decimal"')}
<div class="wide"><button class="primary" type="submit">Добавить позицию</button></div></form>
<div class="finish"><h3>Работы завершены</h3>{post_button(n,"finish","Завершить работы",csrf)}</div></section>"""
    elif role=="admin" and state=="ready":
        if o["paid_at"]:
            step = f'<p>Оплата подтверждена {dt(o["paid_at"])}.</p>'+post_button(n,"issue","Выдать автомобиль и закрыть",csrf)
        else:
            step = '<p>Зафиксируйте факт оплаты перед выдачей автомобиля.</p>'+post_button(n,"pay","Подтвердить оплату",csrf)
        extras=f'<section class="panel panel-space"><h2>Оплата и выдача</h2>{step}</section>'
    receipt = f'<a class="primary" href="/orders/{n}/receipt">Открыть заказ-наряд</a>' if state=="closed" else ""
    memo=f'<p class="comment">{e(o["comment"])}</p>' if o["comment"] else ""
    return f"""{layout_head}<div class="detail-tools"><a href="/orders">← К заказам</a>{receipt}</div>
<ol class="stages" aria-label="Состояние заказа">{stages}</ol>
<div class="split detail"><section class="panel"><h2>Состав заказа</h2>
<div class="table-wrap"><table><thead><tr><th>Позиция</th><th>Вид</th><th class="numeric">Кол.</th><th class="numeric">Цена</th><th class="numeric">Сумма</th></tr></thead>
<tbody>{''.join(parts)}</tbody></table></div><div class="total"><span>Итоговая стоимость</span><strong>{money(o["total"])}</strong></div>{memo}</section>
<aside class="panel summary"><h2>Назначение и сроки</h2><dl class="details">
<div><dt>Заказчик</dt><dd>{e(o["customer"])}</dd></div><div><dt>Мастер</dt><dd>{e(o["mechanic"] or "Ожидает назначения")}</dd></div>
<div><dt>Ремонтный бокс</dt><dd>{e(o["bay"] or "—")}</dd></div><div><dt>Начало по плану</dt><dd>{dt(o["starts_at"])}</dd></div>
<div><dt>Окончание по плану</dt><dd>{dt(o["ends_at"])}</dd></div></dl></aside></div>{extras}
<section class="panel panel-space"><h2>История заказа</h2><ul class="timeline">{event_list}</ul></section>"""


def manage_page(services, resources, csrf):
    mechanics,bays=resources
    rows="".join(
        f'<tr><td>{e(s["name"])}</td><td>{e(s["specialty"])}</td><td class="numeric">{money(s["price"])}</td>'
        f'<td><form action="/manage/services/toggle" method="post">{token(csrf)}{hidden("service",s["id"])}'
        f'<button class="quiet" type="submit">{"Скрыть" if s["active"] else "Показать"}</button></form></td></tr>'
        for s in services
    )
    options="".join(f'<option value="{e(x)}">{e(x)}</option>' for x in SPECIALTIES[:2])
    staff="".join(f'<li><strong>{e(x["name"])}</strong><small>{e(x["specialty"])}</small></li>' for x in mechanics)
    posts="".join(f'<li>{e(x["name"])}</li>' for x in bays)
    return f"""{top("Администрирование","Справочники","Каталог услуг, сотрудники и ремонтные боксы.")}
<section class="panel"><h2>Услуги</h2><div class="table-wrap"><table><thead><tr><th>Название</th><th>Раздел</th><th class="numeric">Цена</th><th>Каталог</th></tr></thead><tbody>{rows}</tbody></table></div></section>
<section class="panel panel-space"><h2>Новая услуга</h2><form class="form-grid" method="post" action="/manage/services/add">{token(csrf)}
{field("Название","name",extra='maxlength="100"')}
<label><span>Раздел</span><select name="specialty">{options}</select></label>
{field("Описание","description",extra='maxlength="300"')}{field("Цена, ₽","price",extra='inputmode="decimal"')}
<div class="wide"><button class="primary" type="submit">Добавить услугу</button></div></form></section>
<div class="split panel-space"><section class="panel"><h2>Мастера</h2><ul class="timeline">{staff}</ul></section>
<section class="panel"><h2>Ремонтные боксы</h2><ul class="timeline">{posts}</ul></section></div>"""


def receipt_page(o, items):
    n=order_number(o["id"])
    rows="".join(f'<tr><td>{e(i["name"])}</td><td>{KINDS[i["kind"]]}</td><td>{i["quantity"]}</td>'
                 f'<td>{money(i["price"])}</td><td>{money(i["price"]*i["quantity"])}</td></tr>' for i in items)
    return f"""<article class="panel receipt"><div class="receipt-heading">{top("Автосервис","Заказ-наряд "+n)}
<p>Выдача автомобиля · {dt(o["issued_at"])}</p></div>
<dl class="details"><div><dt>Заказчик</dt><dd>{e(o["customer"])}</dd></div><div><dt>Автомобиль</dt><dd>{e(o["model"])} · {e(o["vin"])}</dd></div>
<div><dt>Оплата подтверждена</dt><dd>{dt(o["paid_at"])}</dd></div></dl>
<div class="table-wrap"><table><thead><tr><th>Наименование</th><th>Вид</th><th>Кол.</th><th>Цена</th><th>Стоимость</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="total"><span>Итого</span><strong>{money(o["total"])}</strong></div>
<div class="sign"><span>Заказчик ___________________</span><span>Представитель автосервиса ___________________</span></div></article>
<div class="detail-tools no-print"><a href="/orders/{o["id"]}">← К карточке заказа</a><button class="primary" id="print" type="button">Печать</button></div>
<script src="/print.js" defer></script>"""
