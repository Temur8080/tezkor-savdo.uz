import json
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (
    Branch, BranchInventory, Employee, Order, Product, ProductHistory,
    ProductReservation, Supplier,
)


class ReservationToCartTests(TestCase):
    """Bron savatga ochilganda qoldiq qaytmaydi; faqat sotuv yakunlanganda bron yopiladi."""

    def setUp(self):
        self.user = User.objects.create_superuser('kassir', password='x')
        self.branch = Branch.objects.create(name='Asosiy')
        Employee.objects.create(user=self.user, branch=self.branch, name='Kassir', role='Manager')
        supplier = Supplier.objects.create(name='Test', contract_expiration=date(2030, 1, 1))
        self.hdd = Product.objects.create(
            supplier=supplier, product_name='HDD 1TB', barcode='HDD-1',
            base_price=Decimal('500000'), cost_price=Decimal('10'),
        )
        self.inv = BranchInventory.objects.create(branch=self.branch, product=self.hdd, quantity=5)
        self.client.force_login(self.user)

    def _post(self, name, payload, args=None):
        return self.client.post(
            reverse(name, args=args or []), data=json.dumps(payload), content_type='application/json',
        )

    def _reserve(self, qty=4, **extra):
        resp = self._post('checkout_reserve', {
            'cart': [{'id': self.hdd.id, 'qty': qty, 'price': 500000}],
            'customerName': 'Ali', 'currency': 'UZS', **extra,
        })
        self.assertTrue(resp.json()['success'], resp.content)
        return ProductReservation.objects.get(pk=resp.json()['reservation_id'])

    def _stock(self):
        self.inv.refresh_from_db()
        return self.inv.quantity

    def test_reserve_holds_stock_and_logs_history(self):
        r = self._reserve(4)
        self.assertEqual(self._stock(), Decimal('1'))
        h = ProductHistory.objects.get(product=self.hdd, event_type=ProductHistory.EVENT_RESERVE)
        self.assertEqual(h.quantity, Decimal('-4'))
        self.assertIn(f'Bron #{r.id}', h.note)

    def test_open_in_cart_keeps_stock_held_and_bron_active(self):
        r = self._reserve(4)
        resp = self._post('reservation_to_cart', {}, args=[r.id])
        data = resp.json()
        self.assertTrue(data['success'], data)
        self.assertEqual(data['cart'][0]['reservedQty'], 4)
        self.assertEqual(data['cart'][0]['stock'], 5)  # 1 bo‘sh + 4 bron
        r.refresh_from_db()
        self.assertEqual(r.status, 'Active')
        self.assertTrue(r.stock_held)
        self.assertEqual(self._stock(), Decimal('1'))

    def test_checkout_with_bron_deducts_only_once(self):
        r = self._reserve(4)
        self._post('reservation_to_cart', {}, args=[r.id])
        resp = self._post('checkout_cash', {
            'cart': [{'id': self.hdd.id, 'qty': 4}], 'currency': 'UZS', 'reservationId': r.id,
        })
        self.assertTrue(resp.json()['success'], resp.content)
        self.assertEqual(self._stock(), Decimal('1'))
        r.refresh_from_db()
        self.assertEqual(r.status, 'Completed')
        self.assertFalse(r.stock_held)

    def test_partial_sale_returns_rest_to_stock(self):
        r = self._reserve(4)
        resp = self._post('checkout_cash', {
            'cart': [{'id': self.hdd.id, 'qty': 1}], 'currency': 'UZS', 'reservationId': r.id,
        })
        self.assertTrue(resp.json()['success'], resp.content)
        self.assertEqual(self._stock(), Decimal('4'))

    def test_failed_checkout_keeps_bron_held(self):
        r = self._reserve(4)
        resp = self._post('checkout_cash', {
            'cart': [{'id': self.hdd.id, 'qty': 99}], 'currency': 'UZS', 'reservationId': r.id,
        })
        self.assertFalse(resp.json()['success'])
        r.refresh_from_db()
        self.assertEqual(r.status, 'Active')
        self.assertTrue(r.stock_held)
        self.assertEqual(self._stock(), Decimal('1'))

    def test_other_sale_without_bron_link_leaves_bron_alone(self):
        r = self._reserve(4)
        self._post('reservation_to_cart', {}, args=[r.id])
        resp = self._post('checkout_cash', {'cart': [{'id': self.hdd.id, 'qty': 1}], 'currency': 'UZS'})
        self.assertTrue(resp.json()['success'], resp.content)
        self.assertEqual(self._stock(), Decimal('0'))
        r.refresh_from_db()
        self.assertEqual(r.status, 'Active')

    def test_rereserving_bron_cart_replaces_old_bron(self):
        old = self._reserve(4)
        new = self._reserve(2, reservationId=old.id)
        old.refresh_from_db()
        self.assertEqual(old.status, 'Completed')
        self.assertEqual(new.status, 'Active')
        self.assertEqual(self._stock(), Decimal('3'))

    def test_cancel_returns_stock_with_history(self):
        r = self._reserve(4)
        self._post('reservation_cancel', {}, args=[r.id])
        self.assertEqual(self._stock(), Decimal('5'))
        h = ProductHistory.objects.get(product=self.hdd, event_type=ProductHistory.EVENT_UNRESERVE)
        self.assertEqual(h.quantity, Decimal('4'))
        self.assertIn('bekor', h.note)
