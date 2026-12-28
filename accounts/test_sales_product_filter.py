from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Branch, Employee, Order, OrderItem, Product, Supplier


class SalesProductFilterTests(TestCase):
    """Sotuvlar ro‘yxatida mahsulot (nomi / shtrix-kodi) bo‘yicha filtr."""

    def setUp(self):
        self.user = User.objects.create_superuser('boss', password='x')
        self.branch = Branch.objects.create(name='Asosiy')
        self.other_branch = Branch.objects.create(name='Ikkinchi')
        self.emp = Employee.objects.create(user=self.user, branch=self.branch, name='Boss', role='Manager')
        supplier = Supplier.objects.create(name='Test', contract_expiration=date(2030, 1, 1))
        self.cam = Product.objects.create(
            supplier=supplier, product_name='Kamera EZ', barcode='CAM-001',
            base_price=Decimal('100'), cost_price=Decimal('50'),
        )
        self.hdd = Product.objects.create(
            supplier=supplier, product_name='HDD 1TB', barcode='HDD-777',
            base_price=Decimal('200'), cost_price=Decimal('100'),
        )
        self.cam_item = self._sell(self.cam, self.branch)
        self.hdd_item = self._sell(self.hdd, self.branch)
        self.cam_other_branch = self._sell(self.cam, self.other_branch)
        self.client.force_login(self.user)

    def _sell(self, product, branch):
        order = Order.objects.create(employee=self.emp, branch=branch, order_status='Completed')
        return OrderItem.objects.create(
            order=order, product=product, quantity=Decimal('1'),
            unit_price=product.base_price, cost_price=product.cost_price,
        )

    def _ids(self, **params):
        resp = self.client.get(reverse('sales_display'), params)
        self.assertEqual(resp.status_code, 200)
        return {i.id for i in resp.context['sales'].object_list}

    def test_no_product_filter_shows_all(self):
        self.assertEqual(
            self._ids(), {self.cam_item.id, self.hdd_item.id, self.cam_other_branch.id}
        )

    def test_filter_by_name_part(self):
        self.assertEqual(self._ids(product_q='kamera'), {self.cam_item.id, self.cam_other_branch.id})

    def test_filter_by_barcode(self):
        self.assertEqual(self._ids(product_q='HDD-777'), {self.hdd_item.id})

    def test_filter_by_datalist_option(self):
        self.assertEqual(self._ids(product_q='HDD 1TB | HDD-777'), {self.hdd_item.id})

    def test_combines_with_branch_filter(self):
        self.assertEqual(
            self._ids(product_q='CAM-001', branch=self.other_branch.id), {self.cam_other_branch.id}
        )

    def test_no_match_returns_empty(self):
        self.assertEqual(self._ids(product_q='yoq-mahsulot'), set())

    def test_datalist_lists_sold_products(self):
        resp = self.client.get(reverse('sales_display'))
        self.assertContains(resp, 'id="sales-product-options"')
        self.assertContains(resp, 'Kamera EZ | CAM-001')
        self.assertContains(resp, 'name="product_q"')

    def test_csv_export_respects_product_filter(self):
        resp = self.client.get(reverse('export_sales_csv'), {'product_q': 'HDD-777'})
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode('utf-8')
        self.assertIn('HDD 1TB', body)
        self.assertNotIn('Kamera EZ', body)
