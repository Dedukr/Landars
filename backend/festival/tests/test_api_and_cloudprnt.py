from __future__ import annotations

import base64
import logging
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from festival.models import (
    FestivalOrder,
    FestivalPrinter,
    FestivalPrintJob,
    FestivalProduct,
)
from festival.services.cloudprnt import create_reprint_batch, handle_poll
from festival.services.orders import place_festival_order

User = get_user_model()


def basic_auth(user, password):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {token}"


def place_order(test_case, **kwargs):
    """place_festival_order + run on_commit print enqueue (TestCase-safe)."""
    with test_case.captureOnCommitCallbacks(execute=True):
        return place_festival_order(**kwargs)


def make_staff(*, email="staff@example.com", festival=True):
    user = User.objects.create_user(
        email=email,
        password="pass12345",
        first_name="A",
        surname="B",
        is_staff=True,
        is_email_verified=True,
    )
    if festival:
        user.user_permissions.add(
            Permission.objects.get(codename="place_festival_order")
        )
    return user


@override_settings(
    FESTIVAL_ENABLED=True,
    FESTIVAL_PRINT_MODE="disabled",
    FESTIVAL_PRINTER_REQUIRED=False,
)
class FestivalAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.product = FestivalProduct.objects.create(
            name="Varenyky", price=Decimal("8.50"), vat_rate=0
        )
        self.staff = make_staff()

    def test_anonymous_rejected(self):
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 401)

    def test_non_staff_rejected(self):
        user = User.objects.create_user(
            email="cust@example.com",
            password="pass12345",
            first_name="C",
            surname="D",
            is_email_verified=True,
        )
        self.client.force_authenticate(user=user)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 403)

    def test_staff_without_perm_rejected(self):
        user = make_staff(email="noperm@example.com", festival=False)
        self.client.force_authenticate(user=user)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 403)

    def test_staff_with_perm_lists_products(self):
        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["results"]), 1)
        self.assertEqual(resp.data["results"][0]["image"], "")

    def test_filling_image_falls_back_to_product_image(self):
        from festival.models import FestivalFilling

        self.product.image_url = "https://example.com/varenyky.jpg"
        self.product.save(update_fields=["image_url"])
        potato = FestivalFilling.objects.create(
            product=self.product,
            name="Potato",
            image_url="https://example.com/potato.jpg",
            is_active=True,
        )
        FestivalFilling.objects.create(
            product=self.product,
            name="Cheese",
            is_active=True,
        )

        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 200)
        fillings = resp.data["results"][0]["fillings"]
        images = {f["name"]: f["image"] for f in fillings}
        self.assertEqual(images["Potato"], "https://example.com/potato.jpg")
        self.assertEqual(images["Cheese"], "https://example.com/varenyky.jpg")
        self.assertEqual(
            set(fillings[0].keys()), {"id", "name", "image", "description", "allergens"}
        )
        self.assertEqual(potato.image_url, "https://example.com/potato.jpg")

    def test_products_list_omits_inactive_additions(self):
        from festival.models import FestivalAddition, FestivalAdditionClass

        addition_class = FestivalAdditionClass.objects.create(name="Soft drinks")
        FestivalAddition.objects.create(
            name="Cola",
            addition_class=addition_class,
            price=Decimal("1.50"),
            is_active=True,
        )
        FestivalAddition.objects.create(
            name="Retired drink",
            addition_class=addition_class,
            price=Decimal("2.00"),
            is_active=False,
        )
        self.product.addition_class = addition_class
        self.product.save(update_fields=["addition_class"])

        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 200)
        additions = resp.data["results"][0]["additions"]
        self.assertEqual([a["name"] for a in additions], ["Cola"])

    def test_products_list_omits_inactive_category(self):
        from festival.models import FestivalCategory

        hidden = FestivalCategory.objects.create(name="Off menu", is_active=False)
        FestivalProduct.objects.create(
            name="Hidden dumpling",
            category=hidden,
            price=Decimal("6.00"),
            is_active=True,
        )
        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 200)
        names = [row["name"] for row in resp.data["results"]]
        self.assertIn("Varenyky", names)
        self.assertNotIn("Hidden dumpling", names)

    def test_place_order(self):
        self.client.force_authenticate(user=self.staff)
        rid = str(uuid.uuid4())
        resp = self.client.post(
            "/api/festival/orders/",
            {"client_request_id": rid, "items": [{"product_id": self.product.id, "quantity": 2}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["total_price"], "17.00")
        self.assertFalse(resp.data["replayed"])

        resp2 = self.client.post(
            "/api/festival/orders/",
            {"client_request_id": rid, "items": [{"product_id": self.product.id, "quantity": 2}]},
            format="json",
        )
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(resp2.data["replayed"])

    def test_staff_products_expose_calculated_half_price(self):
        self.product.price = Decimal("8.99")
        self.product.allow_half_portion = True
        self.product.half_portion = "125g"
        self.product.save()
        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 200)
        row = next(item for item in resp.data["results"] if item["id"] == self.product.id)
        self.assertTrue(row["allow_half_portion"])
        self.assertEqual(row["half_portion"], "125g")
        self.assertEqual(row["half_price"], "4.50")
        self.assertNotIn("half_price_override", row)

    def test_invalid_portion_size_rejected(self):
        self.client.force_authenticate(user=self.staff)
        resp = self.client.post(
            "/api/festival/orders/",
            {
                "client_request_id": str(uuid.uuid4()),
                "items": [
                    {
                        "product_id": self.product.id,
                        "quantity": 1,
                        "portion_size": "SMALL",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_half_portion_rejected_when_product_disallows_it(self):
        self.client.force_authenticate(user=self.staff)
        resp = self.client.post(
            "/api/festival/orders/",
            {
                "client_request_id": str(uuid.uuid4()),
                "items": [
                    {
                        "product_id": self.product.id,
                        "quantity": 1,
                        "portion_size": "HALF",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "half_portion_unavailable")

    def test_explicit_full_replays_omitted_portion_order(self):
        self.client.force_authenticate(user=self.staff)
        rid = str(uuid.uuid4())
        first = self.client.post(
            "/api/festival/orders/",
            {
                "client_request_id": rid,
                "items": [{"product_id": self.product.id, "quantity": 1}],
            },
            format="json",
        )
        self.assertEqual(first.status_code, 201)
        second = self.client.post(
            "/api/festival/orders/",
            {
                "client_request_id": rid,
                "items": [
                    {
                        "product_id": self.product.id,
                        "quantity": 1,
                        "portion_size": "FULL",
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["replayed"])

    def test_no_cancellation_endpoint(self):
        self.client.force_authenticate(user=self.staff)
        resp = self.client.post("/api/festival/orders/1/cancel/", {}, format="json")
        self.assertEqual(resp.status_code, 404)

    @override_settings(FESTIVAL_ENABLED=False)
    def test_feature_disabled(self):
        self.client.force_authenticate(user=self.staff)
        resp = self.client.get("/api/festival/products/")
        self.assertEqual(resp.status_code, 503)


@override_settings(
    FESTIVAL_ENABLED=True,
    FESTIVAL_PRINT_MODE="cloudprnt",
    FESTIVAL_PRINTER_REQUIRED=True,
    FESTIVAL_ALLOW_ORDERS_WHEN_PRINTER_OFFLINE=False,
    FESTIVAL_CLOUDPRNT_USERNAME="festival-printer",
    FESTIVAL_CLOUDPRNT_PASSWORD="test-secret-password",
    FESTIVAL_PRINTER_STALE_SECONDS=60,
    FESTIVAL_CLOUDPRNT_JOB_FORMAT="plain",
)
class CloudPRNTProtocolTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = make_staff()
        self.product = FestivalProduct.objects.create(
            name="Varenyky", price=Decimal("8.50"), vat_rate=0
        )
        self.printer = FestivalPrinter.objects.create(
            name="Main",
            mac_address="001C62000000",
            is_active=True,
            last_seen_at=timezone.now(),
            last_status_code="200",
            last_status_text="OK",
        )
        self.auth = basic_auth("festival-printer", "test-secret-password")
        self.url = "/api/festival/cloudprnt/"

    def _post_poll(self, **overrides):
        body = {
            "status": "23 6 0 0 0 0 0 0 0 ",
            "printerMAC": "00:1C:62:00:00:00",
            "statusCode": "200%20OK",
            "printingInProgress": False,
            "clientAction": None,
        }
        body.update(overrides)
        return self.client.post(
            self.url,
            body,
            format="json",
            HTTP_AUTHORIZATION=self.auth,
        )

    def test_missing_auth(self):
        resp = self.client.post(self.url, {}, format="json")
        self.assertEqual(resp.status_code, 401)
        self.assertIn("WWW-Authenticate", resp)

    def test_invalid_auth(self):
        resp = self.client.post(
            self.url,
            {},
            format="json",
            HTTP_AUTHORIZATION=basic_auth("festival-printer", "wrong"),
        )
        self.assertEqual(resp.status_code, 401)

    def test_empty_queue(self):
        resp = self._post_poll()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["jobReady"], False)

    def test_full_lifecycle_customer_then_kitchen(self):
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        # First job customer
        resp = self._post_poll()
        self.assertTrue(resp.data["jobReady"])
        token = resp.data["jobToken"]
        self.assertEqual(resp.data["mediaTypes"], ["text/plain"])
        self.assertEqual(resp.data["deleteMethod"], "DELETE")

        get = self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": token},
            HTTP_AUTHORIZATION=self.auth,
            HTTP_ACCEPT="text/plain",
        )
        self.assertEqual(get.status_code, 200)
        self.assertIn("text/plain", get["Content-Type"])
        body1 = get.content
        self.assertIn(b"INVOICE", body1)
        # £ must be CP437 0x9C on the wire (not UTF-8 C2 A3 mojibake).
        self.assertIn("£".encode("cp437"), body1)
        self.assertNotIn("£".encode("utf-8"), body1)

        # Repeated GET same bytes
        get2 = self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": token},
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertEqual(get2.content, body1)

        delete = self.client.delete(
            f"{self.url}?mac=001C62000000&token={token}&code=200%20OK",
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertEqual(delete.status_code, 200)
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.PRINTED)

        # Idempotent DELETE
        delete2 = self.client.delete(
            f"{self.url}?mac=001C62000000&token={token}&code=200%20OK",
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertEqual(delete2.status_code, 200)

        # Second job kitchen
        resp = self._post_poll()
        self.assertTrue(resp.data["jobReady"])
        token2 = resp.data["jobToken"]
        get = self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": token2},
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertIn(b"KITCHEN", get.content)
        self.client.delete(
            f"{self.url}?mac=001C62000000&token={token2}&code=200%20OK",
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertEqual(
            FestivalPrintJob.objects.filter(
                status=FestivalPrintJob.Status.PRINTED
            ).count(),
            2,
        )

    def test_no_interleaving_between_orders(self):
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        # Drain queue recording job types/order
        sequence = []
        for _ in range(4):
            resp = self._post_poll()
            self.assertTrue(resp.data["jobReady"])
            token = resp.data["jobToken"]
            job = FestivalPrintJob.objects.get(job_token=token)
            sequence.append((job.order_id, job.job_type, job.sequence))
            self.client.get(
                self.url,
                {"mac": "001C62000000", "type": "text/plain", "token": token},
                HTTP_AUTHORIZATION=self.auth,
            )
            self.client.delete(
                f"{self.url}?mac=001C62000000&token={token}&code=200%20OK",
                HTTP_AUTHORIZATION=self.auth,
            )
        # First order customer+kitchen before second order starts
        self.assertEqual(sequence[0][2], 1)
        self.assertEqual(sequence[1][2], 2)
        self.assertEqual(sequence[0][0], sequence[1][0])
        self.assertNotEqual(sequence[1][0], sequence[2][0])
        self.assertEqual(sequence[2][2], 1)
        self.assertEqual(sequence[3][2], 2)
        self.assertLess(sequence[0][0], sequence[2][0])
        self.assertEqual(sequence[0][1], FestivalPrintJob.JobType.CUSTOMER)
        self.assertEqual(sequence[1][1], FestivalPrintJob.JobType.KITCHEN)

    def test_job_get_accepts_star_text_plain_accept_header(self):
        """TSP100IV sends Accept: text/plain; DRF must not 406 before the handler."""
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        resp = self._post_poll()
        token = resp.data["jobToken"]
        get = self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": token},
            HTTP_AUTHORIZATION=self.auth,
            HTTP_ACCEPT="text/plain",
        )
        self.assertEqual(get.status_code, 200)
        self.assertIn(b"INVOICE", get.content)
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertIsNotNone(job.fetched_at)

    def test_lost_post_response_reoffers_same_token(self):
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        first = self._post_poll()
        token = first.data["jobToken"]
        # Printer never got response / never set jobToken; re-poll
        second = self._post_poll()
        self.assertTrue(second.data["jobReady"])
        self.assertEqual(second.data["jobToken"], token)
        self.assertEqual(
            FestivalPrintJob.objects.filter(
                status=FestivalPrintJob.Status.CLAIMED
            ).count(),
            1,
        )

    def test_server_setting_get_http_only(self):
        resp = self.client.get(self.url, HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data.get("protocol"), "HTTP")
        self.assertEqual(
            resp.data.get("settingForHTTP", {}).get("pollingTimeSec"),
            2,
        )

    def test_unknown_mac(self):
        resp = self._post_poll(printerMAC="00:11:22:33:44:55")
        self.assertEqual(resp.status_code, 403)

    def test_terminal_media_error_sync_retries_customer_before_kitchen(self):
        place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        resp = self._post_poll()
        token = resp.data["jobToken"]
        self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": token},
            HTTP_AUTHORIZATION=self.auth,
        )
        with mock.patch("festival.tasks.send_festival_alert_task"):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.delete(
                    f"{self.url}?mac=001C62000000&token={token}"
                    f"&code=510%20Incompatible%20media%20type",
                    HTTP_AUTHORIZATION=self.auth,
                )
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CANCELLED)
        replacement = FestivalPrintJob.objects.get(retry_of=job)
        self.assertEqual(replacement.status, FestivalPrintJob.Status.READY)
        self.assertEqual(replacement.job_type, FestivalPrintJob.JobType.CUSTOMER)
        kitchen = FestivalPrintJob.objects.get(
            order=job.order, job_type=FestivalPrintJob.JobType.KITCHEN
        )
        self.assertEqual(kitchen.status, FestivalPrintJob.Status.READY)
        self.assertEqual(kitchen.batch_uuid, replacement.batch_uuid)
        # Next claim must be customer retry, not kitchen.
        nxt = self._post_poll()
        self.assertTrue(nxt.data["jobReady"])
        self.assertEqual(nxt.data["jobToken"], str(replacement.job_token))

    def test_reprint_contains_copy(self):
        result = place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        jobs = create_reprint_batch(result.order, is_copy=True)
        self.assertTrue(all(j.is_reprint for j in jobs))
        self.assertIn("COPY", jobs[0].payload_text)

    def test_reprint_rejected_when_print_mode_disabled(self):
        from festival.services.cloudprnt import CloudPRNTError

        result = place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        )
        existing_jobs = FestivalPrintJob.objects.count()
        with override_settings(FESTIVAL_PRINT_MODE="disabled"):
            with self.assertRaisesMessage(
                CloudPRNTError, "Festival print mode is disabled"
            ):
                create_reprint_batch(result.order, is_copy=True)
        self.assertEqual(FestivalPrintJob.objects.count(), existing_jobs)

    def test_create_test_print_job_queued_and_pollable(self):
        from festival.services.cloudprnt import create_test_print_job

        job = create_test_print_job(self.printer)
        self.assertEqual(job.job_type, FestivalPrintJob.JobType.TEST)
        self.assertIsNone(job.order_id)
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertIn("TEST PAGE", job.payload_text)
        self.assertIn(self.printer.name, job.payload_text)
        self.assertNotIn(self.printer.mac_address, job.payload_text)
        self.assertNotIn("MAC ", job.payload_text)

        resp = self._post_poll()
        self.assertTrue(resp.data["jobReady"])
        self.assertEqual(resp.data["jobToken"], str(job.job_token))

        get = self.client.get(
            self.url,
            {"mac": "001C62000000", "type": "text/plain", "token": job.job_token},
            HTTP_AUTHORIZATION=self.auth,
            HTTP_ACCEPT="text/plain",
        )
        self.assertEqual(get.status_code, 200)
        self.assertIn(b"TEST PAGE", get.content)
        self.assertIn(b"CloudPRNT printing works", get.content)

    def test_create_test_print_job_rejected_when_disabled(self):
        from festival.services.cloudprnt import CloudPRNTError, create_test_print_job

        with override_settings(FESTIVAL_PRINT_MODE="disabled"):
            with self.assertRaisesMessage(
                CloudPRNTError, "Festival print mode is disabled"
            ):
                create_test_print_job(self.printer)

    def test_create_test_print_job_rejected_when_inactive(self):
        from festival.services.cloudprnt import CloudPRNTError, create_test_print_job

        self.printer.is_active = False
        self.printer.save(update_fields=["is_active"])
        with self.assertRaisesMessage(CloudPRNTError, "Printer is not active"):
            create_test_print_job(self.printer)

    def test_admin_print_test_page_button_queues_job(self):
        from django.urls import reverse

        staff = make_staff(email="printer-admin@example.com")
        staff.user_permissions.add(
            Permission.objects.get(codename="change_festivalprinter")
        )
        self.client.force_login(staff)
        url = reverse(
            "admin:festival_festivalprinter_print_test_page",
            args=[self.printer.pk],
        )
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 302)
        job = FestivalPrintJob.objects.get(job_type=FestivalPrintJob.JobType.TEST)
        self.assertEqual(job.printer_id, self.printer.pk)
        self.assertIsNone(job.order_id)

    def test_orders_accepted_and_queued_when_printer_stale(self):
        # Orders are always accepted (73afdca): the tickets wait in the queue until the printer is back.
        self.printer.last_seen_at = timezone.now() - timedelta(minutes=10)
        self.printer.save(update_fields=["last_seen_at"])
        self.assertFalse(self.printer.is_online)
        self.client.force_authenticate(user=self.user)
        # Tickets are queued after commit; the offline alert and the delayed check are not under test.
        with mock.patch("festival.services.alerts.alert_unprinted_print_jobs"), mock.patch(
            "festival.tasks.verify_festival_order_prints.apply_async"
        ), self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(
                "/api/festival/orders/",
                {
                    "client_request_id": str(uuid.uuid4()),
                    "items": [{"product_id": self.product.id, "quantity": 1}],
                },
                format="json",
            )
        self.assertEqual(resp.status_code, 201, resp.data)
        jobs = FestivalPrintJob.objects.filter(order__isnull=False)
        self.assertTrue(jobs.exists())
        self.assertEqual({job.printer_id for job in jobs}, {self.printer.pk})


@override_settings(
    FESTIVAL_ENABLED=True,
    FESTIVAL_PRINT_MODE="cloudprnt",
    FESTIVAL_PRINTER_REQUIRED=True,
    FESTIVAL_ALLOW_ORDERS_WHEN_PRINTER_OFFLINE=False,
    FESTIVAL_CLOUDPRNT_USERNAME="festival-printer",
    FESTIVAL_CLOUDPRNT_PASSWORD="test-secret-password",
    FESTIVAL_PRINTER_STALE_SECONDS=60,
    FESTIVAL_CLOUDPRNT_JOB_FORMAT="plain",
)
class PrintRecoveryTests(TestCase):
    def setUp(self):
        self.user = make_staff()
        self.product = FestivalProduct.objects.create(
            name="Varenyky", price=Decimal("8.50"), vat_rate=0
        )
        self.printer = FestivalPrinter.objects.create(
            name="Main",
            mac_address="001C62000000",
            is_active=True,
            last_seen_at=timezone.now(),
            last_status_code="200",
            last_status_text="OK",
        )

    def _poll(self):
        return handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "200%20OK",
                "printingInProgress": False,
            }
        )

    def _place_order(self):
        return place_order(
            self,
            user=self.user,
            client_request_id=uuid.uuid4(),
            items=[{"product_id": self.product.id, "quantity": 1}],
        ).order

    def _fail_claimed_job(self):
        """Claim the next job and mark it FAILED like a 51x DELETE would."""
        result = self._poll()
        job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
        job.status = FestivalPrintJob.Status.FAILED
        job.last_error = "510 Incompatible media type"
        job.save(update_fields=["status", "last_error", "updated_at"])
        self.printer.refresh_from_db()
        self.printer.current_job_token = None
        self.printer.save(update_fields=["current_job_token"])
        return job

    def test_poll_retries_failed_job_while_online(self):
        order = self._place_order()
        failed = self._fail_claimed_job()

        # Batch is blocked while the job is FAILED.
        with mock.patch("festival.services.alerts.send_festival_alert"):
            # First poll recreates a READY replacement and claims it.
            result = self._poll()

        failed.refresh_from_db()
        self.assertEqual(failed.status, FestivalPrintJob.Status.CANCELLED)
        replacement = FestivalPrintJob.objects.get(retry_of=failed)
        self.assertEqual(replacement.status, FestivalPrintJob.Status.CLAIMED)
        self.assertEqual(result["jobToken"], str(replacement.job_token))
        self.assertEqual(replacement.payload_text, failed.payload_text)

        remaining = FestivalPrintJob.objects.filter(
            order=order, status=FestivalPrintJob.Status.READY
        ).count()
        self.assertEqual(remaining, 1)  # kitchen still waiting

    def test_failed_jobs_keep_retrying_without_cap(self):
        self._place_order()
        job = self._fail_claimed_job()
        with mock.patch("festival.services.alerts.send_festival_alert"):
            for _ in range(6):
                result = self._poll()
                self.assertTrue(result["jobReady"])
                job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
                self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
                job.status = FestivalPrintJob.Status.FAILED
                job.last_error = "510 Incompatible media type"
                job.save(update_fields=["status", "last_error", "updated_at"])
                self.printer.current_job_token = None
                self.printer.save(update_fields=["current_job_token"])

        # Still gets another replacement — no give-up after N failures.
        with mock.patch("festival.services.alerts.send_festival_alert"):
            result = self._poll()
        self.assertTrue(result["jobReady"])
        self.assertTrue(
            FestivalPrintJob.objects.filter(
                job_token=result["jobToken"],
                status=FestivalPrintJob.Status.CLAIMED,
            ).exists()
        )

    def test_stale_claim_requeued(self):
        from festival.tasks import recover_stale_festival_print_claims

        self._place_order()
        result = self._poll()
        job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
        FestivalPrintJob.objects.filter(pk=job.pk).update(
            claimed_at=timezone.now() - timedelta(minutes=11)
        )

        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            recover_stale_festival_print_claims()
            self.assertTrue(alert.called)
            alert_text = alert.call_args[0][0]
            self.assertIn("Customer", alert_text)
            self.assertIn("Varenyky", alert_text)
            self.assertIn("<pre>", alert_text)
            self.assertIn("Tickets in this event", alert_text)

        job.refresh_from_db()
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertIsNone(job.claimed_at)
        self.printer.refresh_from_db()
        self.assertIsNone(self.printer.current_job_token)
        # Next poll re-offers the recovered job.
        self.assertTrue(self._poll()["jobReady"])

    def test_stale_claim_repeat_recovery_silent(self):
        from festival.tasks import recover_stale_festival_print_claims

        self._place_order()
        result = self._poll()
        job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
        # Already recovered once — repeat recovery must not Telegram again.
        FestivalPrintJob.objects.filter(pk=job.pk).update(
            claimed_at=timezone.now() - timedelta(minutes=11),
            stale_requeue_count=1,
        )
        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            recover_stale_festival_print_claims()
            self.assertFalse(alert.called)
        job.refresh_from_db()
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertEqual(job.stale_requeue_count, 2)

    def test_fresh_claim_not_requeued(self):
        from festival.tasks import recover_stale_festival_print_claims

        self._place_order()
        result = self._poll()
        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            recover_stale_festival_print_claims()
            self.assertFalse(alert.called)
        job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)

    @override_settings(FESTIVAL_ALLOW_ORDERS_WHEN_PRINTER_OFFLINE=True)
    def test_order_while_printer_offline_alerts_immediately(self):
        from django.core.cache import cache

        cache.delete("festival:alert:printer-offline:watermark")
        self.printer.last_seen_at = timezone.now() - timedelta(minutes=10)
        self.printer.save(update_fields=["last_seen_at"])
        with mock.patch(
            "festival.services.alerts.send_festival_alert", return_value=True
        ) as alert, mock.patch(
            "festival.tasks.verify_festival_order_prints.apply_async"
        ):
            order = self._place_order()
            self.assertTrue(alert.called)
            alert_text = alert.call_args[0][0]
            self.assertIn("Printing is stuck", alert_text)
            self.assertIn(f"(order {order.pk})", alert_text)
            self.assertIn("Varenyky", alert_text)
            self.assertIn("<pre>", alert_text)

    def test_verify_alerts_when_online_but_unprinted(self):
        from django.core.cache import cache

        from festival.tasks import verify_festival_order_prints

        cache.delete("festival:alert:printer-offline:watermark")
        with mock.patch("festival.tasks.verify_festival_order_prints.apply_async"):
            order = self._place_order()
        # Printer stays online; tickets never fetched — delayed verify must alert.
        with mock.patch(
            "festival.services.alerts.send_festival_alert", return_value=True
        ) as alert:
            result = verify_festival_order_prints(order.pk)
            self.assertIsNotNone(result)
            self.assertTrue(alert.called)
            alert_text = alert.call_args[0][0]
            self.assertIn("not printed in time", alert_text)
            self.assertIn(f"(order {order.pk})", alert_text)
            self.assertIn("Varenyky", alert_text)

    def test_verify_silent_when_already_printed(self):
        from festival.tasks import verify_festival_order_prints

        with mock.patch("festival.tasks.verify_festival_order_prints.apply_async"):
            order = self._place_order()
        FestivalPrintJob.objects.filter(order=order).update(
            status=FestivalPrintJob.Status.PRINTED
        )
        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            self.assertIsNone(verify_festival_order_prints(order.pk))
            self.assertFalse(alert.called)

    def test_verify_skips_when_offline_already_alerted(self):
        from django.core.cache import cache

        from festival.services.alerts import advance_printer_offline_watermark
        from festival.tasks import verify_festival_order_prints

        cache.delete("festival:alert:printer-offline:watermark")
        with mock.patch("festival.tasks.verify_festival_order_prints.apply_async"):
            order = self._place_order()
        jobs = list(FestivalPrintJob.objects.filter(order=order))
        advance_printer_offline_watermark(max(j.created_at for j in jobs))
        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            self.assertIsNone(verify_festival_order_prints(order.pk))
            self.assertFalse(alert.called)

    def test_printer_offline_alert_when_jobs_pending(self):
        from django.core.cache import cache

        from festival.tasks import check_festival_printer_health

        cache.delete("festival:alert:printer-offline:watermark")
        with mock.patch("festival.tasks.verify_festival_order_prints.apply_async"):
            self._place_order()
        self.printer.last_seen_at = timezone.now() - timedelta(minutes=10)
        self.printer.save(update_fields=["last_seen_at"])
        with mock.patch(
            "festival.services.alerts.send_festival_alert", return_value=True
        ) as alert:
            check_festival_printer_health()
            self.assertTrue(alert.called)
            alert_text = alert.call_args[0][0]
            self.assertIn("Printing is stuck", alert_text)
            self.assertIn("ready", alert_text)
            self.assertIn("claimed", alert_text)
            # Newly placed unprinted tickets include payload details.
            self.assertIn("<pre>", alert_text)
            self.assertIn("Varenyky", alert_text)
            self.assertIn("Tickets in this event", alert_text)

    def test_printer_offline_alert_only_new_tickets(self):
        from django.core.cache import cache

        from festival.services.alerts import advance_printer_offline_watermark
        from festival.tasks import check_festival_printer_health

        first = self._place_order()
        first_jobs = list(
            FestivalPrintJob.objects.filter(order=first).order_by("created_at")
        )
        self.assertTrue(first_jobs)
        advance_printer_offline_watermark(
            max(j.created_at for j in first_jobs)
        )
        cache.delete("festival:alert:printer-offline")

        second = self._place_order()
        self.printer.last_seen_at = timezone.now() - timedelta(minutes=10)
        self.printer.save(update_fields=["last_seen_at"])
        with mock.patch(
            "festival.services.alerts.send_festival_alert", return_value=True
        ) as alert:
            check_festival_printer_health()
            self.assertTrue(alert.called)
            alert_text = alert.call_args[0][0]
            self.assertIn("Printing is stuck", alert_text)
            self.assertIn(f"(order {second.pk})", alert_text)
            # Past order tickets are not re-dumped.
            self.assertNotIn(f"(order {first.pk})", alert_text)

    def test_printer_offline_no_alert_when_no_new_jobs(self):
        from festival.services.alerts import advance_printer_offline_watermark
        from festival.tasks import check_festival_printer_health

        order = self._place_order()
        jobs = list(FestivalPrintJob.objects.filter(order=order))
        advance_printer_offline_watermark(max(j.created_at for j in jobs))
        self.printer.last_seen_at = timezone.now() - timedelta(minutes=10)
        self.printer.save(update_fields=["last_seen_at"])
        with mock.patch(
            "festival.services.alerts.send_festival_alert", return_value=True
        ) as alert:
            check_festival_printer_health()
            self.assertFalse(alert.called)

    def test_printer_online_no_alert(self):
        from festival.tasks import check_festival_printer_health

        self._place_order()
        with mock.patch("festival.services.alerts.send_festival_alert") as alert:
            check_festival_printer_health()
            self.assertFalse(alert.called)

    def test_failed_job_alert_contains_ticket_details(self):
        from festival.services.cloudprnt import failed_job_alert_text

        order = self._place_order()
        job = self._fail_claimed_job()
        text = failed_job_alert_text(job)
        self.assertIn(f"#{order.order_number}", text)
        self.assertIn("Varenyky", text)
        self.assertIn("£8.50", text)
        self.assertIn("510 Incompatible media type", text)

    def test_terminal_failure_sends_alert_with_details(self):
        from festival.services.cloudprnt import handle_job_delete

        self._place_order()
        token = self._poll()["jobToken"]
        with mock.patch("festival.tasks.send_festival_alert_task") as task:
            with self.captureOnCommitCallbacks(execute=True):
                handle_job_delete(
                    mac="001C62000000",
                    token=token,
                    code="510 Incompatible media type",
                )
            task.delay.assert_called_once()
            text = task.delay.call_args[0][0]
        self.assertIn("Ticket print FAILED", text)
        self.assertIn("Varenyky", text)

    def test_idle_poll_after_fetch_does_not_requeue(self):
        from festival.services.cloudprnt import handle_job_get

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
        self.assertIsNotNone(job.fetched_at)

        # Star polls during print, often without printingInProgress. Requeueing
        # here would make it GET the same ticket again and fill the buffer.
        result = self._poll()
        job.refresh_from_db()
        self.assertFalse(result["jobReady"])
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
        self.assertEqual(job.stale_requeue_count, 0)
        self.assertEqual(job.completion_source, "")

    def test_poll_during_print_does_not_reoffer_fetched_job(self):
        from festival.services.cloudprnt import handle_job_get

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        result = handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "220%20Printing%20In%20Progress",
                "jobToken": token,
                "printingInProgress": True,
            }
        )
        self.assertFalse(result["jobReady"])
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
        self.assertEqual(job.stale_requeue_count, 0)

    def test_cover_open_then_closed_reoffers_same_job(self):
        from festival.services.cloudprnt import handle_job_get

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        closed = handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "420%20Cover%20Open",
                "jobToken": token,
                "printingInProgress": False,
            }
        )
        self.assertFalse(closed["jobReady"])
        resumed = handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "200%20OK",
                "jobToken": token,
                "printingInProgress": False,
            }
        )
        self.assertTrue(resumed["jobReady"])
        self.assertEqual(resumed["jobToken"], token)
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)

    def test_busy_then_idle_does_not_reoffer_fetched_job(self):
        from festival.services.cloudprnt import handle_job_get

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "220%20Printing%20In%20Progress",
                "jobToken": token,
                "printingInProgress": True,
            }
        )
        result = handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "200%20OK",
                "jobToken": token,
                "printingInProgress": False,
            }
        )
        self.assertFalse(result["jobReady"])

    def test_cover_open_attention_on_status_payload(self):
        from festival.services.cloudprnt import printer_status_payload

        self.printer.last_status_code = "420"
        self.printer.last_status_text = "Cover Open"
        self.printer.last_seen_at = timezone.now()
        self.printer.save(
            update_fields=["last_status_code", "last_status_text", "last_seen_at"]
        )
        payload = printer_status_payload()
        self.assertFalse(payload["online"])
        self.assertTrue(payload["can_accept_orders"])
        self.assertIn("cover open", payload["attention"].lower())

    def test_status_lists_pending_kitchen_tickets(self):
        from festival.services.cloudprnt import printer_status_payload

        order = self._place_order()
        self.printer.last_status_code = "420"
        self.printer.last_status_text = "Cover Open"
        self.printer.last_seen_at = timezone.now()
        self.printer.save(
            update_fields=["last_status_code", "last_status_text", "last_seen_at"]
        )
        payload = printer_status_payload()
        self.assertEqual(payload["pending_ticket_total"], 1)
        self.assertEqual(len(payload["pending_tickets"]), 1)
        ticket = payload["pending_tickets"][0]
        self.assertEqual(ticket["order_id"], order.pk)
        self.assertEqual(ticket["order_number"], str(order.order_number))
        self.assertEqual(ticket["job_type"], FestivalPrintJob.JobType.KITCHEN)
        self.assertEqual(ticket["items"][0]["name"], "Varenyky")
        self.assertEqual(ticket["items"][0]["quantity"], 1)

        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.get("/api/festival/status/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["pending_tickets"]), 1)
        self.assertEqual(resp.data["pending_ticket_total"], 1)

    def test_unstick_requeues_claimed_job_and_clears_token(self):
        from festival.services.cloudprnt import handle_job_get, unstick_festival_printer

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.current_job_token, job.job_token)

        result = unstick_festival_printer()
        self.assertEqual(result["requeued"], 1)
        job.refresh_from_db()
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertIsNone(job.claimed_at)
        self.assertIn("Manual unstick", job.audit_note)
        self.printer.refresh_from_db()
        self.assertIsNone(self.printer.current_job_token)
        self.assertEqual(
            FestivalPrintJob.objects.filter(
                status=FestivalPrintJob.Status.CLAIMED
            ).count(),
            0,
        )

        client = APIClient()
        client.force_authenticate(user=self.user)
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        resp = client.post("/api/festival/printer/unstick/", {}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(resp.data["requeued"], 1)
        self.assertEqual(
            FestivalPrintJob.objects.filter(
                status=FestivalPrintJob.Status.CLAIMED
            ).count(),
            0,
        )

    def test_unstick_rejects_anonymous(self):
        client = APIClient()
        resp = client.post("/api/festival/printer/unstick/", {}, format="json")
        self.assertIn(resp.status_code, (401, 403))

    def test_lost_delete_requeues_after_grace_period(self):
        from festival.services.cloudprnt import (
            FETCHED_JOB_IDLE_REQUEUE_SECONDS,
            handle_job_get,
        )

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        job = FestivalPrintJob.objects.get(job_token=token)
        FestivalPrintJob.objects.filter(pk=job.pk).update(
            fetched_at=timezone.now()
            - timedelta(seconds=FETCHED_JOB_IDLE_REQUEUE_SECONDS + 1)
        )

        result = self._poll()
        job.refresh_from_db()
        self.assertNotEqual(job.status, FestivalPrintJob.Status.PRINTED)
        self.assertGreaterEqual(job.stale_requeue_count, 1)
        self.assertTrue(result["jobReady"])
        self.assertEqual(result["jobToken"], str(job.job_token))
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)

    def test_printing_status_keeps_till_online(self):
        from festival.services.cloudprnt import printer_status_payload

        self.printer.last_status_code = "220"
        self.printer.last_status_text = "Printing In Progress"
        self.printer.last_seen_at = timezone.now()
        self.printer.save(update_fields=["last_status_code", "last_status_text", "last_seen_at"])
        self.assertTrue(self.printer.is_online)
        payload = printer_status_payload()
        self.assertTrue(payload["online"])
        self.assertTrue(payload["can_accept_orders"])

        self.printer.last_status_code = "221"
        self.printer.last_status_text = "Output Paper Present"
        self.printer.save(update_fields=["last_status_code", "last_status_text"])
        self.printer.refresh_from_db()
        self.assertTrue(self.printer.is_online)

    def test_get_fetches_do_not_exhaust_stale_requeue_budget(self):
        from festival.services.cloudprnt import handle_job_get
        from festival.tasks import MAX_STALE_CLAIM_REQUEUES, recover_stale_festival_print_claims

        self._place_order()
        token = self._poll()["jobToken"]
        for _ in range(MAX_STALE_CLAIM_REQUEUES + 2):
            handle_job_get(
                mac="001C62000000", media_type="text/plain", token=token
            )
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertGreaterEqual(job.attempt_count, MAX_STALE_CLAIM_REQUEUES + 2)
        self.assertEqual(job.stale_requeue_count, 0)
        FestivalPrintJob.objects.filter(pk=job.pk).update(
            claimed_at=timezone.now() - timedelta(minutes=11),
            fetched_at=timezone.now() - timedelta(minutes=11),
        )
        with mock.patch("festival.services.alerts.send_festival_alert"):
            recover_stale_festival_print_claims()
        job.refresh_from_db()
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertEqual(job.stale_requeue_count, 1)

    def test_transient_delete_keeps_claimed(self):
        from festival.services.cloudprnt import handle_job_delete

        self._place_order()
        token = self._poll()["jobToken"]
        handle_job_delete(
            mac="001C62000000",
            token=token,
            code="410 Paper empty",
        )
        job = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(job.status, FestivalPrintJob.Status.CLAIMED)
        self.assertTrue("410" in job.last_result_code or "Paper" in job.last_error)

    def test_busy_status_does_not_claim(self):
        self._place_order()
        result = handle_poll(
            {
                "printerMAC": "00:1C:62:00:00:00",
                "statusCode": "220%20Printer%20busy",
                "printingInProgress": False,
            }
        )
        self.assertFalse(result["jobReady"])
        self.assertEqual(
            FestivalPrintJob.objects.filter(
                status=FestivalPrintJob.Status.CLAIMED
            ).count(),
            0,
        )

    def test_cancel_while_claimed_clears_token_and_is_idempotent(self):
        from festival.services.cancellations import cancel_festival_order
        from festival.services.cloudprnt import handle_job_delete, handle_job_get

        owner = make_staff(email="owner@example.com")
        owner.user_permissions.add(
            Permission.objects.get(codename="cancel_festival_order")
        )
        order = self._place_order()
        # Non-cash till orders create an invoice in the same transaction.
        self.assertTrue(order.invoice.invoice_number)
        # Re-assign creator so cancel perm path is clear; use superuser-style via perm.
        token = self._poll()["jobToken"]
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.current_job_token, uuid.UUID(str(token)))

        cancel_festival_order(order=order, user=owner, reason="test cancel")
        self.printer.refresh_from_db()
        self.assertIsNone(self.printer.current_job_token)

        cancelled = FestivalPrintJob.objects.get(job_token=token)
        self.assertEqual(cancelled.status, FestivalPrintJob.Status.CANCELLED)

        # Printer finishing the protocol must not 409.
        payload, ctype = handle_job_get(
            mac="001C62000000", media_type="text/plain", token=token
        )
        self.assertEqual(payload, b"")
        self.assertEqual(ctype, "text/plain")
        handle_job_delete(mac="001C62000000", token=token, code="200 OK")

        self.assertTrue(
            FestivalPrintJob.objects.filter(
                order=order,
                job_type=FestivalPrintJob.JobType.KITCHEN_CANCELLATION,
                status=FestivalPrintJob.Status.READY,
            ).exists()
        )

    def test_poll_retry_keeps_customer_before_kitchen(self):
        order = self._place_order()
        failed = self._fail_claimed_job()
        with mock.patch("festival.services.alerts.send_festival_alert"):
            nxt = self._poll()
        replacement = FestivalPrintJob.objects.get(retry_of=failed)
        kitchen = FestivalPrintJob.objects.get(
            order=order, job_type=FestivalPrintJob.JobType.KITCHEN
        )
        self.assertEqual(kitchen.batch_uuid, replacement.batch_uuid)
        self.assertEqual(nxt["jobToken"], str(replacement.job_token))
        self.assertEqual(replacement.job_type, FestivalPrintJob.JobType.CUSTOMER)

    def test_unfetched_stale_requeues_after_three_minutes(self):
        from festival.tasks import recover_stale_festival_print_claims

        self._place_order()
        result = self._poll()
        job = FestivalPrintJob.objects.get(job_token=result["jobToken"])
        FestivalPrintJob.objects.filter(pk=job.pk).update(
            claimed_at=timezone.now() - timedelta(minutes=4),
            fetched_at=None,
        )
        with mock.patch("festival.services.alerts.send_festival_alert"):
            recover_stale_festival_print_claims()
        job.refresh_from_db()
        self.assertEqual(job.status, FestivalPrintJob.Status.READY)
        self.assertEqual(job.stale_requeue_count, 1)


class SuppressCloudPRNTAuthChallengeTests(TestCase):
    def setUp(self):
        from festival.logging_filters import SuppressCloudPRNTAuthChallenge

        self.filter = SuppressCloudPRNTAuthChallenge()

    def _record(self, *, path, status_code, authorization=None):
        record = logging.LogRecord(
            name="django.request",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="Unauthorized: %s",
            args=(path,),
            exc_info=None,
        )
        record.status_code = status_code
        request = mock.Mock()
        request.path = path
        request.META = {}
        if authorization is not None:
            request.META["HTTP_AUTHORIZATION"] = authorization
        record.request = request
        return record

    def test_suppresses_cloudprnt_401_without_authorization(self):
        record = self._record(
            path="/api/festival/cloudprnt/",
            status_code=401,
        )
        self.assertFalse(self.filter.filter(record))

    def test_keeps_cloudprnt_401_with_bad_credentials(self):
        record = self._record(
            path="/api/festival/cloudprnt/",
            status_code=401,
            authorization="Basic d3Jvbmc6d3Jvbmc=",
        )
        self.assertTrue(self.filter.filter(record))

    def test_keeps_other_paths_and_statuses(self):
        self.assertTrue(
            self.filter.filter(
                self._record(path="/api/orders/", status_code=401)
            )
        )
        self.assertTrue(
            self.filter.filter(
                self._record(path="/api/festival/cloudprnt/", status_code=403)
            )
        )


@override_settings(
    FESTIVAL_ENABLED=True,
    FESTIVAL_PRINT_MODE="cloudprnt",
    FESTIVAL_PRINTER_REQUIRED=True,
    FESTIVAL_ALLOW_ORDERS_WHEN_PRINTER_OFFLINE=False,
    FESTIVAL_CLOUDPRNT_USERNAME="festival-printer",
    FESTIVAL_CLOUDPRNT_PASSWORD="test-secret-password",
    FESTIVAL_CLOUDPRNT_JOB_FORMAT="markup",
)
class CloudPRNTMarkupTests(TestCase):
    def setUp(self):
        from festival.services.cputil import reset_cputil_cache

        reset_cputil_cache()
        self.client = APIClient()
        self.user = make_staff()
        self.product = FestivalProduct.objects.create(
            name="Varenyky", price=Decimal("8.50"), vat_rate=0
        )
        self.printer = FestivalPrinter.objects.create(
            name="Main",
            mac_address="001C62000000",
            is_active=True,
            last_seen_at=timezone.now(),
            last_status_code="200",
            last_status_text="OK",
        )
        self.auth = basic_auth("festival-printer", "test-secret-password")
        self.url = "/api/festival/cloudprnt/"

    def tearDown(self):
        from festival.services.cputil import reset_cputil_cache

        reset_cputil_cache()

    def _post_poll(self, **extra):
        body = {
            "printerMAC": "00:1C:62:00:00:00",
            "statusCode": "200%20OK",
            "printingInProgress": False,
        }
        body.update(extra)
        return self.client.post(
            self.url,
            body,
            format="json",
            HTTP_AUTHORIZATION=self.auth,
        )

    @mock.patch("festival.services.cputil.cputil_available", return_value=True)
    @mock.patch(
        "festival.services.cputil.convert_markup",
        return_value=b"\x1b@STARPRNT-TEST",
    )
    def test_markup_preconvert_at_enqueue_and_get_serves_binary(
        self, mock_convert, _mock_avail
    ):
        with self.captureOnCommitCallbacks(execute=True):
            place_festival_order(
                user=self.user,
                client_request_id=uuid.uuid4(),
                items=[{"product_id": self.product.id, "quantity": 1}],
            )
        # Enqueue converts markup → StarPRNT (customer + kitchen).
        self.assertGreaterEqual(mock_convert.call_count, 2)

        customer = FestivalPrintJob.objects.filter(
            job_type=FestivalPrintJob.JobType.CUSTOMER
        ).first()
        kitchen = FestivalPrintJob.objects.filter(
            job_type=FestivalPrintJob.JobType.KITCHEN
        ).first()
        self.assertEqual(customer.sequence, 1)
        self.assertEqual(kitchen.sequence, 2)
        self.assertEqual(customer.media_type, "application/vnd.star.starprnt")
        self.assertEqual(kitchen.media_type, "application/vnd.star.starprnt")
        self.assertTrue(customer.payload_binary)
        self.assertEqual(bytes(customer.payload_binary), b"\x1b@STARPRNT-TEST")
        self.assertIn("[magnify:", kitchen.payload_text)
        self.assertIn("£", customer.payload_text)

        resp = self._post_poll()
        self.assertTrue(resp.data["jobReady"])
        self.assertEqual(
            resp.data["mediaTypes"],
            ["application/vnd.star.starprnt"],
        )
        token = resp.data["jobToken"]
        mock_convert.reset_mock()
        get = self.client.get(
            self.url,
            {
                "mac": "001C62000000",
                "type": "application/vnd.star.starprnt",
                "token": token,
            },
            HTTP_AUTHORIZATION=self.auth,
            HTTP_ACCEPT="application/vnd.star.starprnt",
        )
        self.assertEqual(get.status_code, 200)
        self.assertEqual(get["Content-Type"], "application/vnd.star.starprnt")
        self.assertEqual(get.content, b"\x1b@STARPRNT-TEST")
        # Instant GET — no CPUtil on download.
        mock_convert.assert_not_called()
        # Repeated GET is deterministic.
        get2 = self.client.get(
            self.url,
            {
                "mac": "001C62000000",
                "type": "application/vnd.star.starprnt",
                "token": token,
            },
            HTTP_AUTHORIZATION=self.auth,
        )
        self.assertEqual(get2.content, get.content)

    @mock.patch("festival.services.cputil.cputil_available", return_value=True)
    def test_markup_preconvert_failure_falls_back_to_convert_on_get(
        self, _mock_avail
    ):
        from festival.services.cputil import CPUtilError, MARKUP_MEDIA_TYPE

        with mock.patch(
            "festival.services.cputil.convert_markup",
            side_effect=[
                CPUtilError("boom"),
                CPUtilError("boom"),
                b"\x1b@STARPRNT-FALLBACK",
            ],
        ) as mock_convert:
            with self.captureOnCommitCallbacks(execute=True):
                place_festival_order(
                    user=self.user,
                    client_request_id=uuid.uuid4(),
                    items=[{"product_id": self.product.id, "quantity": 1}],
                )
            job = FestivalPrintJob.objects.filter(
                job_type=FestivalPrintJob.JobType.CUSTOMER
            ).first()
            self.assertEqual(job.media_type, MARKUP_MEDIA_TYPE)
            self.assertIsNone(job.payload_binary)

            resp = self._post_poll()
            self.assertTrue(resp.data["jobReady"])
            self.assertEqual(
                resp.data["mediaTypes"],
                [
                    "application/vnd.star.starprnt",
                    "text/vnd.star.markup",
                    "text/plain",
                ],
            )
            token = resp.data["jobToken"]
            get = self.client.get(
                self.url,
                {
                    "mac": "001C62000000",
                    "type": "application/vnd.star.starprnt",
                    "token": token,
                },
                HTTP_AUTHORIZATION=self.auth,
                HTTP_ACCEPT="application/vnd.star.starprnt",
            )
            self.assertEqual(get.status_code, 200)
            self.assertEqual(get.content, b"\x1b@STARPRNT-FALLBACK")
            self.assertGreaterEqual(mock_convert.call_count, 3)

    @mock.patch("festival.services.cputil.cputil_available", return_value=False)
    def test_markup_format_falls_back_to_plain_when_cputil_missing(
        self, _mock_avail
    ):
        from festival.services.cputil import active_job_format, reset_cputil_cache

        reset_cputil_cache()
        self.assertEqual(active_job_format(), "plain")
        with self.captureOnCommitCallbacks(execute=True):
            place_festival_order(
                user=self.user,
                client_request_id=uuid.uuid4(),
                items=[{"product_id": self.product.id, "quantity": 1}],
            )
        job = FestivalPrintJob.objects.filter(
            job_type=FestivalPrintJob.JobType.CUSTOMER
        ).first()
        self.assertEqual(job.media_type, "text/plain")
        self.assertNotIn("[magnify:", job.payload_text)
        self.assertIsNone(job.payload_binary)
