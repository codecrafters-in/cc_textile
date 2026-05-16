import base64

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTextileInventoryImport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.location = cls.env["stock.warehouse"].search([], limit=1).lot_stock_id

    def _run_import(self, csv_content):
        wizard = self.env["cc.textile.inventory.import.wizard"].create(
            {
                "upload_file": base64.b64encode(csv_content.encode()),
                "filename": "inventory.csv",
                "location_id": self.location.id,
            }
        )
        wizard.action_import()
        return wizard

    def test_sample_csv_can_be_downloaded_before_upload(self):
        wizard = self.env["cc.textile.inventory.import.wizard"].create({})
        sample_csv = base64.b64decode(wizard.sample_file).decode()
        action = wizard.action_download_sample_csv()

        self.assertTrue(sample_csv.startswith("ItemName,DesignNo,ItemCategoryName"))
        self.assertIn("KURTI,9001,KURTI,PCS,620449,XL,Black", sample_csv)
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertIn("field=sample_file", action["url"])
        self.assertIn("download=true", action["url"])

    def test_import_creates_exact_sparse_variants(self):
        csv_content = """TagItemCode,BarCode,ItemName,ItemCategoryName,UOM,HSNName,HSNCode,DesignNo,SizeName,ColorName,CurrentStock,GSTPercentageForPurchase,PurchasePrice,CostPrice,GSTPercentageForSales,MRP,SellRate,WholeSalesRate,ExpiryDate,StockPointCode,ImageName,OpeningQuantity,InwardQuantity,OutWardQuantity
5872,BC-001,KURTI,KURTI,PCS,620449,620449,TEST-001,XL,Black,7,,0,0,,100,90,0,1/1/1900,0,,0,0,0
5873,BC-002,KURTI,KURTI,PCS,620449,620449,TEST-001,XXL,Red,11,,0,0,,100,90,0,1/1/1900,0,,0,0,0
"""
        wizard = self._run_import(csv_content)

        template = self.env["product.template"].search([("name", "=", "KURTI TEST-001")])
        self.assertEqual(len(template), 1)
        self.assertEqual(template.name, "KURTI TEST-001")
        self.assertEqual(template.list_price, 90.0)
        self.assertFalse(template.allow_out_of_stock_order)

        variants = template.with_context(active_test=False).product_variant_ids
        active_variants = variants.filtered("active")
        self.assertEqual(len(variants), 4)
        self.assertEqual(len(active_variants), 2)
        self.assertEqual(set(active_variants.mapped("barcode")), {"BC-001", "BC-002"})

        black_xl = active_variants.filtered(lambda product: product.barcode == "BC-001")
        red_xxl = active_variants.filtered(lambda product: product.barcode == "BC-002")
        self.assertEqual(black_xl.qty_available, 7.0)
        self.assertEqual(red_xxl.qty_available, 11.0)
        self.assertIn("Generated variants archived: 2", wizard.result_summary)

    def test_import_returns_imported_product_templates_action(self):
        csv_content = """TagItemCode,BarCode,ItemName,ItemCategoryName,UOM,HSNName,HSNCode,DesignNo,SizeName,ColorName,CurrentStock,GSTPercentageForPurchase,PurchasePrice,CostPrice,GSTPercentageForSales,MRP,SellRate,WholeSalesRate,ExpiryDate,StockPointCode,ImageName,OpeningQuantity,InwardQuantity,OutWardQuantity
5875,BC-ACTION,KURTI,KURTI,PCS,620449,620449,TEST-ACTION,XL,Black,4,,0,0,,0,0,0,1/1/1900,0,,0,0,0
"""
        wizard = self.env["cc.textile.inventory.import.wizard"].create(
            {
                "upload_file": base64.b64encode(csv_content.encode()),
                "filename": "inventory.csv",
                "location_id": self.location.id,
            }
        )
        action = wizard.action_import()
        template = self.env["product.template"].search([("name", "=", "KURTI TEST-ACTION")])

        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(action["params"]["next"]["res_model"], "product.template")
        self.assertEqual(action["params"]["next"]["domain"], [("id", "in", template.ids)])

    def test_import_is_idempotent_for_existing_variant_barcodes(self):
        csv_content = """TagItemCode,BarCode,ItemName,ItemCategoryName,UOM,HSNName,HSNCode,DesignNo,SizeName,ColorName,CurrentStock,GSTPercentageForPurchase,PurchasePrice,CostPrice,GSTPercentageForSales,MRP,SellRate,WholeSalesRate,ExpiryDate,StockPointCode,ImageName,OpeningQuantity,InwardQuantity,OutWardQuantity
5874,BC-003,KURTI,KURTI,PCS,620449,620449,TEST-002,XL,Black,3,,0,0,,0,0,0,1/1/1900,0,,0,0,0
"""
        updated_csv_content = """TagItemCode,BarCode,ItemName,ItemCategoryName,UOM,HSNName,HSNCode,DesignNo,SizeName,ColorName,CurrentStock,GSTPercentageForPurchase,PurchasePrice,CostPrice,GSTPercentageForSales,MRP,SellRate,WholeSalesRate,ExpiryDate,StockPointCode,ImageName,OpeningQuantity,InwardQuantity,OutWardQuantity
5874,BC-003,KURTI,KURTI,PCS,620449,620449,TEST-002,XL,Black,5,,0,0,,0,0,0,1/1/1900,0,,0,0,0
"""
        self._run_import(csv_content)
        self._run_import(updated_csv_content)

        template = self.env["product.template"].search([("name", "=", "KURTI TEST-002")])
        self.assertEqual(len(template), 1)
        self.assertFalse(template.allow_out_of_stock_order)
        variant = template.product_variant_ids
        self.assertEqual(variant.barcode, "BC-003")
        self.assertEqual(variant.qty_available, 5.0)

    def test_import_supports_manual_column_mapping(self):
        csv_content = """Product,Ref,Group,Unit,HSN,Garment Size,Shade,EAN,Qty,Sale Tax,Purchase Tax,Price,Cost
Kurti,MAP-001,KURTI,PCS,620449,L,Yellow,BC-MAP-001,6,5,5,250,175
Kurti,MAP-001,KURTI,PCS,620449,XL,Blue,BC-MAP-002,8,5,5,260,180
"""
        wizard = self.env["cc.textile.inventory.import.wizard"].create(
            {
                "upload_file": base64.b64encode(csv_content.encode()),
                "filename": "mapped_inventory.csv",
                "location_id": self.location.id,
                "product_name_column": "Product",
                "reference_column": "Ref",
                "category_column": "Group",
                "uom_column": "Unit",
                "hsn_column": "HSN",
                "barcode_column": "EAN",
                "quantity_column": "Qty",
                "sale_price_column": "Price",
                "cost_column": "Cost",
                "sale_tax_column": "Sale Tax",
                "purchase_tax_column": "Purchase Tax",
                "attribute_1_name": "Size",
                "attribute_1_column": "Garment Size",
                "attribute_2_name": "Color",
                "attribute_2_column": "Shade",
            }
        )
        wizard.action_preview()
        wizard.action_import()

        template = self.env["product.template"].search([("name", "=", "Kurti MAP-001")])
        self.assertEqual(len(template), 1)
        self.assertIn("Detected columns", wizard.preview)
        self.assertEqual(set(template.product_variant_ids.mapped("barcode")), {"BC-MAP-001", "BC-MAP-002"})
        self.assertEqual(template.list_price, 250.0)
        self.assertFalse(template.allow_out_of_stock_order)

    def test_import_disables_sell_when_out_of_stock_on_existing_template(self):
        template = self.env["product.template"].create({
            "name": "KURTI TEST-STOCK-POLICY",
            "default_code": "TEST-STOCK-POLICY",
            "type": "consu",
            "is_storable": True,
            "sale_ok": True,
            "allow_out_of_stock_order": True,
        })
        csv_content = """TagItemCode,BarCode,ItemName,ItemCategoryName,UOM,HSNName,HSNCode,DesignNo,SizeName,ColorName,CurrentStock,GSTPercentageForPurchase,PurchasePrice,CostPrice,GSTPercentageForSales,MRP,SellRate,WholeSalesRate,ExpiryDate,StockPointCode,ImageName,OpeningQuantity,InwardQuantity,OutWardQuantity
5876,BC-STOCK-POLICY,KURTI,KURTI,PCS,620449,620449,TEST-STOCK-POLICY,XL,Black,2,,0,0,,0,0,0,1/1/1900,0,,0,0,0
"""

        self._run_import(csv_content)

        self.assertEqual(template.name, "KURTI TEST-STOCK-POLICY")
        self.assertFalse(template.allow_out_of_stock_order)
