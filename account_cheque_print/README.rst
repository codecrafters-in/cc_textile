=======================================
Cheque Printing (Configurable Layouts)
=======================================

Print vendor payments on any pre-printed bank cheque from Odoo 19.
Depends only on ``account_check_printing`` (Community).

Setup
=====
1. Install the module. Every company gets the layout *Configurable Cheque Format*
   and a starter format "Standard CTS-2010 Cheque (203 x 93 mm)".
2. Accounting > Configuration > Accounting > **Cheque Formats**: adjust the positions (mm,
   measured from the top-left corner of the cheque leaf).
3. Click **Test Print**, print on plain paper, hold it over a real cheque against the
   light and fine-tune. Upload a scan of a blank cheque on the *Calibration* tab to
   preview the alignment in the PDF.
4. Optional: pick a format per bank journal (Journal > Outgoing Payments > Check Printing
   > Cheque Format). Otherwise the first format of the company is used.

Usage
=====
Create an outgoing payment with the **Checks** payment method, confirm it and click
**Print Check** (also available as a list action / "Checks to Print" filter). Numbering,
sent status, *Unmark Sent* and *Void Check* are the standard Odoo features.

Printing accuracy
=================
Layouts are in mm. The Ubuntu/Debian ``wkhtmltopdf`` package (unpatched Qt) prints
at ~77 % of the real size; the module detects this and compensates automatically
(*Scale Correction* = 0 means automatic). Print PDFs at **100 % / Actual size** — never
"Fit to page".
