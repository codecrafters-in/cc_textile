import base64

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_tablet_inventory_transfer")
class TestManualInwardReference(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search([
            ("company_id", "=", cls.env.company.id),
        ], limit=1)
        if not cls.warehouse:
            cls.warehouse = cls.env["stock.warehouse"].create({
                "name": "Manual Inward Warehouse",
                "code": "MIW",
                "company_id": cls.env.company.id,
            })
        cls.vendor = cls.env["res.partner"].create({
            "name": "Manual Inward Vendor",
            "supplier_rank": 1,
            "phone": "98765 43210",
            "city": "Ahmedabad",
        })
        cls.customer = cls.env["res.partner"].create({
            "name": "Manual Inward Customer",
            "customer_rank": 1,
        })
        cls.product = cls.env["product.product"].create({
            "name": "Mapped Cement Bag",
            "type": "consu",
            "is_storable": True,
            "purchase_ok": True,
            "standard_price": 120.0,
        })
        cls.uom = cls.product.uom_id
        cls.photo_data = base64.b64encode(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAGjChXjAAAAAElFTkSuQmCC"
            )
        ).decode()

    def _create_submitted_entry(self):
        entry = self.env["cc.textile.manual.inward"].create({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "line_ids": [Command.create({
                "description": "50kg grey cement bags",
                "quantity": 25.0,
                "unit_text": "bags",
                "notes": "Brand to verify",
            })],
        })
        self._attach_photo(entry.line_ids)
        entry.action_submit()
        return entry

    def _attach_photo(self, line, field_name="source_attachment_ids", name="photo.png"):
        attachment = self.env["ir.attachment"].create({
            "name": name,
            "datas": self.photo_data,
            "mimetype": "image/png",
            "res_model": line._name,
            "res_id": line.id,
        })
        line.write({field_name: [Command.link(attachment.id)]})
        return attachment

    def _map_entry(self, entry, quantity=20.0):
        entry.line_ids.write({
            "mapped_product_id": self.product.id,
            "mapped_quantity": quantity,
            "mapped_uom_id": self.uom.id,
        })
        return entry

    def test_tablet_vendor_search_and_minimal_vendor_creation(self):
        results = self.env["cc.textile.manual.inward"].cc_textile_tablet_search_vendors("Manual Inward")
        result_ids = {row["id"] for row in results}

        self.assertIn(self.vendor.id, result_ids)
        self.assertNotIn(self.customer.id, result_ids)

        created = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_vendor({
            "name": "New Site Vendor",
            "phone": "111",
            "city": "Surat",
        })
        vendor = self.env["res.partner"].browse(created["id"])

        self.assertEqual(vendor.supplier_rank, 1)
        self.assertEqual(vendor.city, "Surat")

    def test_tablet_submit_creates_reference_only_without_real_stock_documents(self):
        payload = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "note": "Received at site gate.",
            "lines": [{
                "description": "White wall putty packets",
                "quantity": 10,
                "unit": "pcs",
                "unit_text": "packets",
                "notes": "Check brand",
                "photos": [{
                    "name": "putty.png",
                    "type": "image/png",
                    "data": self.photo_data,
                }],
            }],
        })
        entry = self.env["cc.textile.manual.inward"].browse(payload["id"])

        self.assertEqual(entry.state, "submitted")
        self.assertEqual(entry.vendor_id, self.vendor)
        self.assertEqual(len(entry.line_ids), 1)
        self.assertEqual(entry.line_ids.description, "White wall putty packets")
        self.assertFalse(entry.line_ids.mapped_uom_id)
        self.assertTrue(entry.stock_reference_id)
        self.assertFalse(entry.purchase_order_id)
        self.assertFalse(entry.direct_receipt_id)
        self.assertFalse(entry.receipt_ids)
        self.assertEqual(entry.source_photo_count, 1)
        self.assertEqual(entry.line_ids.source_preview_attachment_id, entry.line_ids.source_attachment_ids[:1])

    def test_tablet_submit_requires_photo_for_each_line(self):
        with self.assertRaises(UserError):
            self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
                "vendor_id": self.vendor.id,
                "warehouse_id": self.warehouse.id,
                "lines": [{
                    "description": "Loose cement bags",
                    "quantity": 4,
                    "unit_text": "bags",
                    "photos": [],
                }],
            })

    def test_tablet_submit_is_idempotent_with_tablet_token(self):
        values = {
            "tablet_token": "manual-inward-test-token",
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "lines": [{
                "description": "Tile boxes",
                "quantity": 2,
                "unit": "pcs",
                "unit_text": "boxes",
                "photos": [{
                    "name": "tiles.png",
                    "type": "image/png",
                    "data": self.photo_data,
                }],
            }],
        }

        first = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry(values)
        second = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry(values)

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(
            self.env["cc.textile.manual.inward"].search_count([("tablet_token", "=", values["tablet_token"])]),
            1,
        )

    def test_purchase_order_creation_uses_mapping_and_stock_reference(self):
        entry = self._map_entry(self._create_submitted_entry(), quantity=20.0)

        action = entry.action_create_purchase_order()
        po = entry.purchase_order_id

        self.assertEqual(action["res_model"], "purchase.order")
        self.assertEqual(po.partner_id, self.vendor)
        self.assertEqual(po.origin, entry.name)
        self.assertIn(entry.stock_reference_id, po.reference_ids)
        self.assertEqual(len(po.order_line), 1)
        self.assertEqual(po.order_line.product_id, self.product)
        self.assertEqual(po.order_line.product_qty, 20.0)
        self.assertIn("Manual entry: 50kg grey cement bags", po.order_line.name)
        self.assertEqual(entry.state, "po_created")
        self.assertFalse(entry.direct_receipt_id)

        po.button_confirm()
        self.assertTrue(po.picking_ids)
        self.assertIn(entry.stock_reference_id, po.picking_ids.reference_ids)

    def test_direct_receipt_creation_creates_unvalidated_incoming_receipt(self):
        entry = self._map_entry(self._create_submitted_entry(), quantity=12.0)

        action = entry.action_create_direct_receipt()
        picking = entry.direct_receipt_id

        self.assertEqual(action["res_model"], "stock.picking")
        self.assertEqual(picking.partner_id, self.vendor)
        self.assertEqual(picking.origin, entry.name)
        self.assertEqual(picking.picking_type_id.code, "incoming")
        self.assertIn(picking.state, ("confirmed", "assigned"))
        self.assertEqual(picking.move_ids.product_id, self.product)
        self.assertEqual(picking.move_ids.product_uom_qty, 12.0)
        self.assertEqual(picking.move_ids.description_picking, "50kg grey cement bags")
        self.assertEqual(entry.line_ids.stock_move_id, picking.move_ids)
        self.assertEqual(picking.move_ids.cc_manual_inward_line_id, entry.line_ids)
        self.assertIn(entry.stock_reference_id, picking.reference_ids)
        self.assertEqual(entry.state, "receipt_created")

    def test_direct_receipt_keeps_duplicate_manual_lines_separate(self):
        entry = self.env["cc.textile.manual.inward"].create({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "line_ids": [
                Command.create({
                    "description": "Cement bag stack one",
                    "quantity": 5,
                    "unit_text": "bags",
                }),
                Command.create({
                    "description": "Cement bag stack two",
                    "quantity": 7,
                    "unit_text": "bags",
                }),
            ],
        })
        for line in entry.line_ids:
            self._attach_photo(line, name=f"source-{line.id}.png")
        entry.action_submit()
        entry.line_ids.write({
            "mapped_product_id": self.product.id,
            "mapped_quantity": 1,
            "mapped_uom_id": self.uom.id,
        })

        entry.action_create_direct_receipt()

        self.assertEqual(len(entry.direct_receipt_id.move_ids), 2)
        self.assertEqual(set(entry.line_ids.mapped("stock_move_id").ids), set(entry.direct_receipt_id.move_ids.ids))

    def test_office_document_creation_requires_submitted_state(self):
        entry = self.env["cc.textile.manual.inward"].create({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "line_ids": [Command.create({
                "description": "Draft putty packet",
                "quantity": 1,
                "unit_text": "packet",
            })],
        })
        self._attach_photo(entry.line_ids)
        self._map_entry(entry)

        with self.assertRaises(UserError):
            entry.action_create_direct_receipt()

    def test_non_storable_product_cannot_be_processed(self):
        entry = self._create_submitted_entry()
        non_storable = self.env["product.product"].create({
            "name": "Non-storable goods",
            "type": "consu",
            "is_storable": False,
            "purchase_ok": True,
        })
        entry.line_ids.write({
            "mapped_product_id": non_storable.id,
            "mapped_quantity": 1,
            "mapped_uom_id": non_storable.uom_id.id,
        })

        with self.assertRaises(UserError):
            entry.action_create_direct_receipt()

    def test_reference_done_requires_real_office_document(self):
        entry = self._map_entry(self._create_submitted_entry())

        with self.assertRaises(UserError):
            entry.action_mark_done()

        entry.action_create_direct_receipt()
        office_photo = self._attach_photo(
            entry.line_ids,
            field_name="verification_attachment_ids",
            name="office.png",
        )
        self.assertEqual(entry.line_ids.verification_preview_attachment_id, office_photo)
        entry.action_mark_done()

        self.assertEqual(entry.state, "done")

    def test_other_unit_requires_and_stores_custom_name(self):
        from odoo.exceptions import UserError

        base_line = {
            "description": "Fabric rolls",
            "quantity": 4,
            "unit": "other",
            "sub_qty": 25,
            "sub_unit": "pcs",
            "photos": [{
                "name": "roll.png",
                "type": "image/png",
                "data": self.photo_data,
            }],
        }

        # "Others" without a unit name is rejected.
        with self.assertRaises(UserError):
            self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
                "vendor_id": self.vendor.id,
                "warehouse_id": self.warehouse.id,
                "lines": [dict(base_line)],
            })

        payload = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "lines": [dict(base_line, unit_text="Roll")],
        })

        entry = self.env["cc.textile.manual.inward"].browse(payload["id"])
        line = entry.line_ids
        self.assertEqual(line.unit, "other")
        self.assertEqual(line.unit_text, "Roll")
        self.assertEqual(line.sub_qty, 25.0)
        line_payload = payload["lines"][0]
        self.assertEqual(line_payload["unit_label"], "Roll")
        self.assertEqual(line_payload["unit_text"], "Roll")

    def test_unit_label_falls_back_to_selection_label(self):
        payload = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "lines": [{
                "description": "Kurti sets",
                "quantity": 3,
                "unit": "set",
                "sub_qty": 5,
                "sub_unit": "pcs",
                "photos": [{
                    "name": "set.png",
                    "type": "image/png",
                    "data": self.photo_data,
                }],
            }],
        })
        self.assertEqual(payload["lines"][0]["unit_label"], "Set")

    def test_update_line_unit_text(self):
        payload = self.env["cc.textile.manual.inward"].cc_textile_tablet_create_entry({
            "vendor_id": self.vendor.id,
            "warehouse_id": self.warehouse.id,
            "lines": [{
                "description": "Boxes of buttons",
                "quantity": 2,
                "unit": "other",
                "unit_text": "Box",
                "sub_qty": 100,
                "sub_unit": "pcs",
                "photos": [{
                    "name": "box.png",
                    "type": "image/png",
                    "data": self.photo_data,
                }],
            }],
        })
        line_id = payload["lines"][0]["id"]

        updated = self.env["cc.textile.manual.inward"].cc_textile_tablet_update_line(
            line_id, {"unit_text": "Carton"}
        )

        self.assertEqual(updated["lines"][0]["unit_text"], "Carton")
        self.assertEqual(updated["lines"][0]["unit_label"], "Carton")
