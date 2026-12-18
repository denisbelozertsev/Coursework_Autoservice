from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest

from autoservice.service import RuleError, Workshop
from autoservice.storage import Database


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db=Database(Path(self.directory.name)/"test.sqlite3")
        self.db.initialize()
        self.app=Workshop(self.db)
        self.client=self.app.lookup("client")
        self.admin=self.app.lookup("admin")
        self.master=self.app.lookup("master")
        self.diagnost=self.app.lookup("diagnost")
        self.vin="XTA210990Y1234567"

    def create(self, services=("1",), key=None, actor=None):
        return self.app.create_order(actor or self.client,self.vin,"Lada 21099","",services,key or secrets.token_urlsafe(24))

    def assign(self, order, master=None, bay=1, starts="2027-03-05T10:00", ends="2027-03-05T11:00"):
        return self.app.assign(self.admin,order,(master or self.master)["id"],bay,starts,ends)

    def state(self, order):
        return self.app.detail(order,self.admin)[0]

    def ready(self):
        order=self.create()
        self.assign(order)
        self.app.set_work_state(self.master,order,"working")
        self.app.set_work_state(self.master,order,"ready")
        return order

    def test_01_complete_cycle(self):
        order=self.create()
        self.assertEqual(self.state(order)["status"],"accepted")
        self.assign(order)
        self.app.set_work_state(self.master,order,"working")
        self.app.add_item(self.master,order,"material","Масло 5W-40, API SN","1","2500")
        self.app.set_work_state(self.master,order,"ready")
        self.app.confirm_payment(self.admin,order)
        self.app.issue(self.admin,order)
        result,items,events=self.app.detail(order,self.client)
        self.assertEqual(result["status"],"closed")
        self.assertEqual(result["total"],300000)
        self.assertEqual({x["kind"] for x in items},{"work","material"})
        self.assertEqual(len(events),7)
        self.assertTrue(result["issued_at"])

    def test_02_invalid_vin_is_not_saved(self):
        count=len(self.app.list_orders(self.client))
        with self.assertRaisesRegex(RuleError,"VIN"):
            self.app.create_order(self.client,"BAD","Lada","",["1"],secrets.token_urlsafe(24))
        self.assertEqual(len(self.app.list_orders(self.client)),count)

    def test_03_empty_basket(self):
        with self.assertRaisesRegex(RuleError,"услуг"):
            self.create(services=())

    def test_04_repeated_form_does_not_create_duplicate(self):
        key=secrets.token_urlsafe(24)
        first=self.create(key=key)
        again=self.create(key=key)
        self.assertEqual(first,again)

    def test_05_disabled_service_rejected(self):
        self.app.catalog_toggle(self.admin,1)
        with self.assertRaisesRegex(RuleError,"каталога"):
            self.create()

    def test_06_customer_access_scope(self):
        order=self.create()
        other=self.app.register("Другой заказчик","other","AnotherDemo!")
        with self.assertRaises(RuleError) as rejection:
            self.app.detail(order,other)
        self.assertEqual(rejection.exception.status,404)
        self.assertEqual(self.app.list_orders(other),[])

    def test_07_mechanic_specialty(self):
        order=self.create()
        with self.assertRaisesRegex(RuleError,"Специализация"):
            self.assign(order,master=self.diagnost)
        self.assertIsNone(self.state(order)["bay_id"])

    def test_08_occupied_bay(self):
        a=self.create()
        b=self.create(services=("4",))
        self.assign(a)
        with self.assertRaisesRegex(RuleError,"Бокс уже занят"):
            self.assign(b,master=self.diagnost)
        self.assertIsNone(self.state(b)["mechanic_id"])

    def test_09_occupied_mechanic(self):
        a=self.create()
        b=self.create()
        self.assign(a)
        with self.assertRaisesRegex(RuleError,"Мастер уже занят"):
            self.assign(b,bay=2)
        self.assertIsNone(self.state(b)["bay"])

    def test_10_parallel_bookings(self):
        first,second=self.create(),self.create(services=("4",))
        def attempt(key):
            order,mechanic=key
            try:
                self.assign(order,master=mechanic)
                return 200
            except RuleError as err:
                return err.status
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(attempt,[(first,self.master),(second,self.diagnost)]))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(sum(self.state(n)["bay_id"] is not None for n in (first,second)),1)

    def test_11_another_mechanic_cannot_update_order(self):
        order=self.create()
        self.assign(order)
        with self.assertRaises(RuleError) as result:
            self.app.set_work_state(self.diagnost,order,"working")
        self.assertEqual(result.exception.status,404)
        self.assertEqual(self.state(order)["status"],"accepted")

    def test_12_finish_before_start(self):
        order=self.create()
        self.assign(order)
        with self.assertRaises(RuleError):
            self.app.set_work_state(self.master,order,"ready")
        self.assertEqual(self.state(order)["status"],"accepted")

    def test_13_issue_requires_payment(self):
        order=self.ready()
        with self.assertRaisesRegex(RuleError,"оплатой"):
            self.app.issue(self.admin,order)
        self.assertEqual(self.state(order)["status"],"ready")

    def test_14_closed_order_is_final(self):
        order=self.ready()
        self.app.confirm_payment(self.admin,order)
        self.app.issue(self.admin,order)
        with self.assertRaises(RuleError):
            self.app.add_item(self.master,order,"material","Фильтр","1","100")
        with self.assertRaises(RuleError):
            self.app.issue(self.admin,order)

    def test_15_touching_intervals_are_allowed(self):
        a=self.create()
        b=self.create()
        self.assign(a)
        self.assign(b,starts="2027-03-05T11:00",ends="2027-03-05T12:00")
        self.assertEqual(self.state(b)["bay_id"],1)

    def test_16_catalog_access_and_money(self):
        with self.assertRaises(RuleError):
            self.app.catalog_create(self.client,"Новая услуга","Описание","Диагностика","1500")
        self.app.catalog_create(self.admin,"Новая услуга","Описание","Диагностика","1500,50")
        row=next(s for s in self.app.catalog() if s["name"]=="Новая услуга")
        self.assertEqual(row["price"],150050)

    def test_17_password_and_session_rotation(self):
        with self.assertRaises(RuleError):
            self.app.authenticate("client","wrong")
        user=self.app.authenticate("client","AutoDemo26!")
        first=self.app.new_session()
        second=self.app.new_session(user,first)
        self.assertEqual(self.app.session(first),(None,None))
        self.assertEqual(self.app.session(second)[1]["id"],self.client["id"])


if __name__ == "__main__":
    unittest.main()
