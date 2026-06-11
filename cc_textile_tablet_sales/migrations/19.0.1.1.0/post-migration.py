def migrate(cr, version):
    # Legacy tablet orders only carry origin "Tablet Sales" (untranslated DB
    # value for English-created orders); reclassify them so they show up under
    # the new "Tablet Orders To Approve" menu instead of the website one.
    cr.execute(
        """
        UPDATE sale_order
           SET cc_textile_order_now_source = 'tablet'
         WHERE origin = 'Tablet Sales'
           AND cc_textile_order_now_requires_approval = TRUE
        """
    )
