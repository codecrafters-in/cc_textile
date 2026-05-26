import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";


export class TextileTabletSalesAction extends Component {
    static template = "cc_textile_tablet_sales.TabletSalesAction";
    static props = {
        action: Object,
        actionId: { type: Number, optional: true },
        className: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.isBarcodeScannerSupported = isBarcodeScannerSupported();
        this.productSearchTimer = null;
        this.customerSearchTimer = null;
        this.state = useState({
            loading: true,
            step: 1,
            mode: "scan",
            bootstrap: {},
            customers: [],
            customerQuery: "",
            customerFormOpen: false,
            newCustomer: {
                name: "",
                mobile: "",
                vat: "",
                street: "",
                customer_type_id: "",
            },
            order: null,
            productQuery: "",
            activeCategoryId: false,
            products: [],
            selectedProduct: null,
            comboOptions: [],
            comboLoading: false,
            scanBarcodeValue: "",
            scanQuantity: 1,
            discountType: "percent",
            discountValue: 0,
            nextLocalLineId: 1,
            busy: false,
        });
        onWillStart(async () => {
            await this.load();
        });
    }

    get order() {
        return this.state.order || {};
    }

    get hasOrder() {
        return Boolean(this.state.order && this.state.order.partner?.id);
    }

    get isConfirmedOrder() {
        return Boolean(this.state.order && this.state.order.id);
    }

    get customerTypes() {
        return this.state.bootstrap.customer_types || [];
    }

    get categories() {
        return this.state.bootstrap.categories || [];
    }

    get topCategories() {
        return this.categories.filter((category) => !category.parent_id).slice(0, 8);
    }

    get childCategories() {
        if (!this.state.activeCategoryId) {
            return [];
        }
        return this.categories
            .filter((category) => category.parent_id === this.state.activeCategoryId)
            .slice(0, 12);
    }

    get selectedCustomerInitials() {
        const name = this.order.partner?.name || "";
        return this.initials(name);
    }

    get canEditOrder() {
        return this.hasOrder && this.order.can_edit;
    }

    get canConfirmOrder() {
        return this.canEditOrder && (this.order.lines || []).length;
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.bootstrap = await this.call("cc_textile_tablet_bootstrap");
            await this.searchCustomers();
        } finally {
            this.state.loading = false;
        }
    }

    async call(method, args = [], kwargs = {}) {
        try {
            return await this.orm.call("sale.order", method, args, kwargs);
        } catch (error) {
            const message = error.data?.message || error.message || _t("Something went wrong.");
            this.notification.add(message, { type: "danger" });
            throw error;
        }
    }

    initials(name) {
        return (name || "")
            .split(" ")
            .filter(Boolean)
            .slice(0, 2)
            .map((part) => part[0]?.toUpperCase())
            .join("") || "C";
    }

    formatQty(value) {
        const number = Number(value || 0);
        return Number.isInteger(number) ? String(number) : number.toFixed(2);
    }

    parseNumber(value, fallback = 0) {
        const number = Number.parseFloat(value);
        return Number.isFinite(number) ? number : fallback;
    }

    scheduleCustomerSearch() {
        clearTimeout(this.customerSearchTimer);
        this.customerSearchTimer = setTimeout(() => this.searchCustomers(), 250);
    }

    async searchCustomers() {
        this.state.customers = await this.call("cc_textile_tablet_search_customers", [
            this.state.customerQuery,
            14,
        ]);
    }

    async selectCustomer(customer) {
        this.state.busy = true;
        try {
            this.state.order = await this.call("cc_textile_tablet_start_order", [customer.id]);
            this.state.step = 2;
            await this.searchProducts();
        } finally {
            this.state.busy = false;
        }
    }

    toggleCustomerForm() {
        this.state.customerFormOpen = !this.state.customerFormOpen;
    }

    async createCustomer() {
        if (!this.state.newCustomer.name.trim()) {
            this.notification.add(_t("Enter the customer name."), { type: "warning" });
            return;
        }
        this.state.busy = true;
        try {
            const customer = await this.call("cc_textile_tablet_create_customer", [this.state.newCustomer]);
            await this.selectCustomer(customer);
            this.state.newCustomer = {
                name: "",
                mobile: "",
                vat: "",
                street: "",
                customer_type_id: "",
            };
            this.state.customerFormOpen = false;
        } finally {
            this.state.busy = false;
        }
    }

    setStep(step) {
        if (step > 1 && !this.hasOrder) {
            return;
        }
        if (step > 2 && !(this.order.lines || []).length) {
            return;
        }
        this.state.step = step;
    }

    setMode(mode) {
        this.state.mode = mode;
        if (mode === "browse") {
            this.searchProducts();
        }
    }

    setCategory(categoryId) {
        this.state.activeCategoryId = categoryId || false;
        this.searchProducts();
    }

    scheduleProductSearch() {
        clearTimeout(this.productSearchTimer);
        this.productSearchTimer = setTimeout(() => this.searchProducts(), 250);
    }

    async searchProducts() {
        if (!this.hasOrder) {
            return;
        }
        this.state.products = await this.call("cc_textile_tablet_search_products_for_partner", [
            this.order.partner.id,
            this.cartLinesForServer(),
            this.state.productQuery,
            this.state.activeCategoryId || false,
            36,
        ]);
    }

    async openMobileScanner() {
        let barcode;
        try {
            barcode = await scanBarcode(this.env, "environment");
        } catch (error) {
            this.notification.add(error.message || _t("Could not open the camera scanner."), {
                type: "warning",
            });
            return;
        }
        if (barcode) {
            this.state.scanBarcodeValue = barcode;
            await this.scanManualBarcode();
        }
    }

    onBarcodeKeydown(ev) {
        if (ev.key === "Enter") {
            this.scanManualBarcode();
        }
    }

    async scanManualBarcode() {
        if (!this.state.scanBarcodeValue.trim()) {
            this.notification.add(_t("Enter a barcode first."), { type: "warning" });
            return;
        }
        const product = await this.call("cc_textile_tablet_scan_barcode_for_partner", [
            this.order.partner.id,
            this.cartLinesForServer(),
            this.state.scanBarcodeValue,
        ]);
        this.state.selectedProduct = product;
        this.state.comboOptions = [];
        if (product.is_combo) {
            await this.loadComboOptions(product);
        }
    }

    async selectProduct(product) {
        this.state.selectedProduct = product;
        this.state.scanQuantity = 1;
        this.state.comboOptions = [];
        if (product.is_combo) {
            await this.loadComboOptions(product);
        }
    }

    async loadComboOptions(product) {
        this.state.comboLoading = true;
        try {
            this.state.comboOptions = await this.call("cc_textile_tablet_get_combo_options_for_partner", [
                this.order.partner.id,
                product.id,
                this.cartLinesForServer(),
            ]);
            if (!this.state.comboOptions.length) {
                this.notification.add(_t("No available set options were found for this product."), {
                    type: "warning",
                });
            }
        } finally {
            this.state.comboLoading = false;
        }
    }

    async addSelectedProduct(comboOption = null) {
        const product = this.state.selectedProduct;
        if (!product) {
            return;
        }
        const quantity = Math.max(1, this.parseNumber(this.state.scanQuantity, 1));
        await this.addProduct(product, quantity, comboOption);
        this.state.scanBarcodeValue = "";
        this.state.selectedProduct = null;
        this.state.comboOptions = [];
        this.state.scanQuantity = 1;
    }

    async addProduct(product, quantity = 1, comboOption = null) {
        if (!this.canEditOrder) {
            return;
        }
        this.state.busy = true;
        try {
            if (product.is_combo && !comboOption) {
                await this.selectProduct(product);
                return;
            }
            const comboItemId = comboOption?.combo_item_id || false;
            const draftLines = [...(this.order.lines || [])];
            const existingLineIndex = draftLines.findIndex(
                (line) => line.product_id === product.id && (line.combo_item_id || false) === comboItemId
            );
            if (existingLineIndex >= 0) {
                const existingLine = draftLines[existingLineIndex];
                draftLines[existingLineIndex] = {
                    ...existingLine,
                    quantity: Number(existingLine.quantity || 0) + quantity,
                };
            } else {
                const localId = `draft-${this.state.nextLocalLineId++}`;
                const price = comboOption ? comboOption.price : product.price;
                draftLines.push({
                    id: localId,
                    local_id: localId,
                    product_id: product.id,
                    combo_item_id: comboItemId,
                    quantity,
                    price_unit: price,
                    price_manually_set: false,
                    discount: 0,
                });
            }
            this.state.order = { ...this.order, lines: draftLines };
            await this.refreshDraftOrder();
            await this.searchProducts();
        } finally {
            this.state.busy = false;
        }
    }

    async changeLineQuantity(line, delta) {
        const quantity = Math.max(0, Number(line.quantity || 0) + delta);
        await this.updateLine(line, { quantity });
    }

    async onLineInput(line, field, ev) {
        const value = this.parseNumber(ev.target.value, 0);
        const values = { [field]: value };
        if (field === "price_unit") {
            values.price_manually_set = true;
        }
        await this.updateLine(line, values);
    }

    async updateLine(line, values) {
        if (!this.canEditOrder) {
            return;
        }
        if (!this.isConfirmedOrder) {
            const nextQuantity = Object.prototype.hasOwnProperty.call(values, "quantity")
                ? Number(values.quantity || 0)
                : Number(line.quantity || 0);
            const draftLines = (this.order.lines || []).map((orderLine) => (
                orderLine.local_id === line.local_id ? { ...orderLine, ...values } : orderLine
            ));
            this.state.order = {
                ...this.order,
                lines: nextQuantity <= 0
                    ? draftLines.filter((orderLine) => orderLine.local_id !== line.local_id)
                    : draftLines,
            };
            await this.refreshDraftOrder();
            await this.searchProducts();
            return;
        }
        this.state.order = await this.call("cc_textile_tablet_update_line", [
            line.id,
            Object.prototype.hasOwnProperty.call(values, "quantity") ? values.quantity : null,
            Object.prototype.hasOwnProperty.call(values, "price_unit") ? values.price_unit : null,
            Object.prototype.hasOwnProperty.call(values, "discount") ? values.discount : null,
        ]);
        await this.searchProducts();
    }

    async removeLine(line) {
        if (!this.canEditOrder) {
            return;
        }
        if (!this.isConfirmedOrder) {
            this.state.order.lines = (this.order.lines || []).filter(
                (orderLine) => orderLine.local_id !== line.local_id
            );
            await this.refreshDraftOrder();
            await this.searchProducts();
            return;
        }
        this.state.order = await this.call("cc_textile_tablet_remove_line", [line.id]);
        await this.searchProducts();
    }

    async applyOrderDiscount() {
        if (!this.canEditOrder) {
            return;
        }
        if (!this.isConfirmedOrder) {
            await this.refreshDraftOrder();
            return;
        }
        this.state.order = await this.call("cc_textile_tablet_apply_order_discount", [
            this.order.id,
            this.state.discountType === "amount" ? "amount" : "percent",
            this.parseNumber(this.state.discountValue, 0),
        ]);
    }

    async confirmOrder() {
        if (!this.canConfirmOrder) {
            return;
        }
        this.state.busy = true;
        try {
            if (this.isConfirmedOrder) {
                this.state.order = await this.call("cc_textile_tablet_confirm_order", [this.order.id]);
            } else {
                this.state.order = await this.call("cc_textile_tablet_confirm_order_from_tablet", [
                    this.order.partner.id,
                    this.cartLinesForServer(),
                    this.state.discountType === "amount" ? "amount" : "percent",
                    this.parseNumber(this.state.discountValue, 0),
                ]);
            }
        } finally {
            this.state.busy = false;
        }
        this.state.step = 4;
    }

    cartLinesForServer() {
        return (this.order.lines || []).map((line) => ({
            local_id: line.local_id || line.id,
            product_id: line.product_id,
            combo_item_id: line.combo_item_id || false,
            quantity: Number(line.quantity || 0),
            price_unit: Number(line.price_unit || 0),
            price_manually_set: Boolean(line.price_manually_set),
            discount: Number(line.discount || 0),
        }));
    }

    async refreshDraftOrder() {
        if (!this.hasOrder || this.isConfirmedOrder) {
            return;
        }
        this.state.order = await this.call("cc_textile_tablet_preview_order", [
            this.order.partner.id,
            this.cartLinesForServer(),
            this.state.discountType === "amount" ? "amount" : "percent",
            this.parseNumber(this.state.discountValue, 0),
        ]);
    }

    createNewOrder() {
        this.state.step = 1;
        this.state.mode = "scan";
        this.state.order = null;
        this.state.products = [];
        this.state.selectedProduct = null;
        this.state.comboOptions = [];
        this.state.scanBarcodeValue = "";
        this.state.scanQuantity = 1;
        this.state.discountType = "percent";
        this.state.discountValue = 0;
        this.state.nextLocalLineId = 1;
        this.searchCustomers();
    }

    async openOrder() {
        if (!this.isConfirmedOrder) {
            return;
        }
        const action = await this.call("cc_textile_tablet_open_order", [this.order.id]);
        await this.action.doAction(action);
    }

    async printOrder() {
        if (!this.isConfirmedOrder) {
            return;
        }
        const action = await this.call("cc_textile_tablet_print_order", [this.order.id]);
        await this.action.doAction(action);
    }

    async sendWhatsapp() {
        if (!this.isConfirmedOrder) {
            return;
        }
        const action = await this.call("cc_textile_tablet_whatsapp_action", [this.order.id]);
        await this.action.doAction(action);
    }
}

registry.category("actions").add("cc_textile_tablet_sales.action", TextileTabletSalesAction);
