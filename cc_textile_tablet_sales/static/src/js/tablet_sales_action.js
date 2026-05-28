import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";


export class TextileTabletSalesAction extends Component {
    static template = "cc_textile_tablet_sales.TabletSalesAction";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialogs = useService("dialog");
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
            variantPickerState: {
                open: false,
                templateData: null,
                selected: {},
                loading: false,
            },
            setPickerState: {
                open: false,
                selectorData: null,
                selected: {},
                pendingProduct: null,
                loading: false,
            },
            logistics: {
                transport_id: null,
                transport_name: "",
                transport_phone: "",
                agent_id: null,
                agent_name: "",
                agent_mobile: "",
                delivery_date: "",
                payment_term_id: null,
                remarks: "",
            },
            logisticsTransportQuery: "",
            logisticsTransportResults: [],
            logisticsAgentQuery: "",
            logisticsAgentResults: [],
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

    get paymentTerms() {
        return this.state.bootstrap.payment_terms || [];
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
            this.initLogisticsFromOrder(this.state.order);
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
            if (product.has_variants && !comboOption) {
                await this.openVariantPicker(product);
                return;
            }
            if (product.is_combo && !comboOption) {
                if (product.is_textile_set) {
                    await this.openSetPicker(product);
                } else {
                    await this.selectProduct(product);
                }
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
                    this.logisticsForServer(),
                ]);
            }
        } finally {
            this.state.busy = false;
        }
        this.state.step = 5;
    }

    // ── Variant Picker ────────────────────────────────────────────────────────

    async openVariantPicker(product) {
        this.state.variantPickerState.open = true;
        this.state.variantPickerState.templateData = null;
        this.state.variantPickerState.selected = {};
        this.state.variantPickerState.loading = true;
        try {
            const data = await this.call("cc_textile_tablet_get_template_variant_data", [
                this.order.partner.id,
                product.template_id,
                this.cartLinesForServer(),
            ]);
            this.state.variantPickerState.templateData = data;
        } finally {
            this.state.variantPickerState.loading = false;
        }
    }

    closeVariantPicker() {
        this.state.variantPickerState.open = false;
        this.state.variantPickerState.templateData = null;
        this.state.variantPickerState.selected = {};
        this.state.variantPickerState.loading = false;
    }

    selectVariantValue(attributeId, ptavId) {
        this.state.variantPickerState.selected = {
            ...this.state.variantPickerState.selected,
            [String(attributeId)]: ptavId,
        };
    }

    isVariantValueAvailable(attributeId, ptavId) {
        const data = this.state.variantPickerState.templateData;
        const selected = this.state.variantPickerState.selected;
        if (!data) return false;
        const candidate = { ...selected, [String(attributeId)]: ptavId };
        return (data.variants || []).some((variant) => {
            if (!variant.is_available) return false;
            return Object.entries(candidate).every(
                ([attrId, valId]) => String(variant.key[attrId]) === String(valId)
            );
        });
    }

    get resolvedVariant() {
        const data = this.state.variantPickerState.templateData;
        const selected = this.state.variantPickerState.selected;
        if (!data) return null;
        const attrs = data.attributes || [];
        if (!attrs.every((attr) => selected[String(attr.id)] !== undefined)) return null;
        return (
            (data.variants || []).find((variant) =>
                attrs.every(
                    (attr) => String(variant.key[String(attr.id)]) === String(selected[String(attr.id)])
                )
            ) || null
        );
    }

    async confirmVariantSelection() {
        const variant = this.resolvedVariant;
        if (!variant || !variant.is_available) return;
        const quantity = Math.max(1, this.parseNumber(this.state.scanQuantity, 1));
        const syntheticProduct = {
            id: variant.id,
            template_id: this.state.variantPickerState.templateData.template_id,
            price: variant.price,
            is_combo: false,
            is_textile_set: false,
            has_variants: false,
        };
        this.closeVariantPicker();
        await this.addProduct(syntheticProduct, quantity);
    }

    // ── Set / Combo Attribute Picker ──────────────────────────────────────────

    async openSetPicker(product) {
        this.state.setPickerState.pendingProduct = product;
        this.state.setPickerState.selectorData = null;
        this.state.setPickerState.selected = {};
        this.state.setPickerState.open = true;
        this.state.setPickerState.loading = true;
        try {
            const data = await this.call("cc_textile_tablet_get_set_selector_data", [
                this.order.partner.id,
                product.id,
                this.cartLinesForServer(),
            ]);
            this.state.setPickerState.selectorData = data;
            const options = data.options || [];
            if (options.length === 1) {
                this.state.setPickerState.selected = { ...options[0].key };
            }
        } finally {
            this.state.setPickerState.loading = false;
        }
    }

    closeSetPicker() {
        this.state.setPickerState.open = false;
        this.state.setPickerState.selectorData = null;
        this.state.setPickerState.selected = {};
        this.state.setPickerState.pendingProduct = null;
        this.state.setPickerState.loading = false;
    }

    selectSetValue(attributeId, valueId) {
        const data = this.state.setPickerState.selectorData;
        const newSelected = { ...this.state.setPickerState.selected, [String(attributeId)]: valueId };
        if (data) {
            const attrs = data.attributes || [];
            for (const attr of attrs) {
                const attrIdStr = String(attr.id);
                if (attrIdStr === String(attributeId)) continue;
                if (newSelected[attrIdStr] !== undefined) {
                    const stillValid = (data.options || []).some(
                        (option) => option.is_available && this._setOptionMatchesSelection(option, attrs, newSelected)
                    );
                    if (!stillValid) delete newSelected[attrIdStr];
                }
            }
        }
        this.state.setPickerState.selected = newSelected;
    }

    isSetValueAvailable(attributeId, valueId) {
        const data = this.state.setPickerState.selectorData;
        const selected = this.state.setPickerState.selected;
        if (!data) return false;
        const candidate = { ...selected, [String(attributeId)]: valueId };
        return (data.options || []).some(
            (option) => option.is_available && this._setOptionMatchesSelection(option, data.attributes || [], candidate)
        );
    }

    _setOptionMatchesSelection(option, attributes, selected) {
        for (const attr of attributes) {
            const attrId = String(attr.id);
            const selVal = selected[attrId];
            if (selVal === undefined) continue;
            if (String(option.key[attrId]) !== String(selVal)) return false;
        }
        return true;
    }

    get resolvedSetOption() {
        const data = this.state.setPickerState.selectorData;
        const selected = this.state.setPickerState.selected;
        if (!data) return null;
        const attrs = data.attributes || [];
        if (attrs.length === 0) {
            return (data.options || []).find((option) => option.is_available) || null;
        }
        if (!attrs.every((attr) => selected[String(attr.id)] !== undefined)) return null;
        return (
            (data.options || []).find((option) => this._setOptionMatchesSelection(option, attrs, selected)) || null
        );
    }

    async confirmSetSelection() {
        const option = this.resolvedSetOption;
        if (!option || !option.is_available) return;
        const pendingProduct = this.state.setPickerState.pendingProduct;
        const quantity = Math.max(1, this.parseNumber(this.state.scanQuantity, 1));
        const comboOption = {
            combo_item_id: option.combo_item_id,
            price: option.final_price,
        };
        this.closeSetPicker();
        await this.addProduct(pendingProduct, quantity, comboOption);
    }

    // ── Logistics ─────────────────────────────────────────────────────────────

    initLogisticsFromOrder(order) {
        const defaults = order.logistics_defaults || {};
        this.state.logistics.agent_id = defaults.agent_id || null;
        this.state.logistics.agent_name = defaults.agent_name || "";
        this.state.logistics.agent_mobile = defaults.agent_mobile || "";
        this.state.logistics.payment_term_id = defaults.payment_term_id || null;
        if (defaults.agent_name) {
            this.state.logisticsAgentQuery = defaults.agent_name;
        }
    }

    scheduleLogisticsTransportSearch() {
        clearTimeout(this._transportSearchTimer);
        this._transportSearchTimer = setTimeout(() => this.searchLogisticsTransports(), 250);
    }

    async searchLogisticsTransports() {
        const query = this.state.logisticsTransportQuery.trim();
        this.state.logisticsTransportResults = await this.call(
            "cc_textile_tablet_search_transports",
            [query, 8]
        );
    }

    selectLogisticsTransport(transport) {
        this.state.logistics.transport_id = transport.id;
        this.state.logistics.transport_name = transport.name;
        this.state.logistics.transport_phone = transport.phone;
        this.state.logisticsTransportQuery = transport.name;
        this.state.logisticsTransportResults = [];
    }

    clearLogisticsTransport() {
        this.state.logistics.transport_id = null;
        this.state.logistics.transport_name = "";
        this.state.logistics.transport_phone = "";
        this.state.logisticsTransportQuery = "";
        this.state.logisticsTransportResults = [];
    }

    scheduleLogisticsAgentSearch() {
        clearTimeout(this._agentSearchTimer);
        this._agentSearchTimer = setTimeout(() => this.searchLogisticsAgents(), 250);
    }

    async searchLogisticsAgents() {
        const query = this.state.logisticsAgentQuery.trim();
        this.state.logisticsAgentResults = await this.call(
            "cc_textile_tablet_search_agents",
            [query, 8]
        );
    }

    selectLogisticsAgent(agent) {
        this.state.logistics.agent_id = agent.id;
        this.state.logistics.agent_name = agent.name;
        this.state.logistics.agent_mobile = agent.mobile;
        this.state.logisticsAgentQuery = agent.name;
        this.state.logisticsAgentResults = [];
    }

    clearLogisticsAgent() {
        this.state.logistics.agent_id = null;
        this.state.logistics.agent_name = "";
        this.state.logistics.agent_mobile = "";
        this.state.logisticsAgentQuery = "";
        this.state.logisticsAgentResults = [];
    }

    onLogisticsPaymentTermChange(ev) {
        const val = parseInt(ev.target.value);
        this.state.logistics.payment_term_id = Number.isFinite(val) ? val : null;
    }

    openCreateTransport() {
        this.dialogs.add(FormViewDialog, {
            resModel: "res.partner",
            context: {
                default_is_transport: true,
                default_name: this.state.logisticsTransportQuery || "",
            },
            title: _t("Create Transport Partner"),
            onRecordSaved: async (record) => {
                const partner = {
                    id: record.resId,
                    name: record.data.name,
                    phone: record.data.phone || "",
                };
                this.selectLogisticsTransport(partner);
                await this.searchLogisticsTransports();
            },
        });
    }

    openCreateAgent() {
        this.dialogs.add(FormViewDialog, {
            resModel: "res.partner",
            context: {
                default_name: this.state.logisticsAgentQuery || "",
            },
            title: _t("Create Agent Contact"),
            onRecordSaved: async (record) => {
                await this.searchLogisticsAgents();
                this.notification.add(
                    _t("Contact created. Please set up the agent record in Agent Commissions, then search again."),
                    { type: "info" }
                );
            },
        });
    }

    logisticsForServer() {
        return {
            transport_id: this.state.logistics.transport_id || null,
            agent_id: this.state.logistics.agent_id || null,
            delivery_date: this.state.logistics.delivery_date || "",
            payment_term_id: this.state.logistics.payment_term_id || null,
            remarks: this.state.logistics.remarks || "",
        };
    }

    // ─────────────────────────────────────────────────────────────────────────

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
        this.state.variantPickerState = { open: false, templateData: null, selected: {}, loading: false };
        this.state.setPickerState = { open: false, selectorData: null, selected: {}, pendingProduct: null, loading: false };
        this.state.logistics = { transport_id: null, transport_name: "", transport_phone: "", agent_id: null, agent_name: "", agent_mobile: "", delivery_date: "", payment_term_id: null, remarks: "" };
        this.state.logisticsTransportQuery = "";
        this.state.logisticsTransportResults = [];
        this.state.logisticsAgentQuery = "";
        this.state.logisticsAgentResults = [];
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
