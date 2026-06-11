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
        this.priceFilterTimer = null;
        this.orderSearchTimer = null;
        this.state = useState({
            appSection: "new_order",
            ordersList: {
                orders: [],
                query: "",
                statusFilter: false,
                kpis: { total: 0, pending: 0, confirmed: 0, cancel: 0 },
                kpisLoading: false,
                loading: false,
                page: 1,
                hasMore: false,
            },
            viewingOrder: null,
            addingToOrderId: false,
            copyModalOrder: null,
            loading: true,
            step: 1,
            mode: "scan",
            bootstrap: {},
            customers: [],
            customerQuery: "",
            order: null,
            productQuery: "",
            activeCategoryId: false,
            priceRange: { min: 0, max: 0 },
            priceMin: false,
            priceMax: false,
            products: [],
            selectedProduct: null,
            comboOptions: [],
            comboLoading: false,
            scanBarcodeValue: "",
            scanQuantity: 1,
            discountType: "percent",
            discountValue: 0,
            notes: {
                discountType: "percent",
                discountValue: "",
                remarks: "",
            },
            nextLocalLineId: 1,
            busy: false,
            quickAddState: {
                open: false,
                loading: false,
                mode: null,
                product: null,
                data: null,
                filter: {},
                quantities: {},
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
            cartDrawerOpen: false,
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

    get categoryGroups() {
        const all = this.categories;
        const roots = all.filter((c) => !c.parent_id);
        const activeId = this.state.activeCategoryId;
        const activeCategory = all.find((c) => c.id === activeId);
        const expandedRootId = activeCategory
            ? (activeCategory.parent_id || activeCategory.id)
            : false;
        return roots.map((root) => {
            const children = all.filter((c) => c.parent_id === root.id);
            return {
                ...root,
                hasChildren: children.length > 0,
                isExpanded: expandedRootId === root.id,
                children,
            };
        });
    }

    get priceSliderStyle() {
        const { min, max } = this.state.priceRange;
        if (!max || max <= min) return "";
        const currentMin = this.state.priceMin !== false ? this.state.priceMin : min;
        const currentMax = this.state.priceMax !== false ? this.state.priceMax : max;
        const minPct = ((currentMin - min) / (max - min)) * 100;
        const maxPct = ((currentMax - min) / (max - min)) * 100;
        return `background: linear-gradient(to right, var(--cc-ts-border) ${minPct}%, var(--cc-ts-purple) ${minPct}%, var(--cc-ts-purple) ${maxPct}%, var(--cc-ts-border) ${maxPct}%)`;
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
        if ((this.state.customerQuery || "").trim().length < 3) {
            this.state.customers = [];
            clearTimeout(this.customerSearchTimer);
            return;
        }
        clearTimeout(this.customerSearchTimer);
        this.customerSearchTimer = setTimeout(() => this.searchCustomers(), 250);
    }

    async searchCustomers() {
        if ((this.state.customerQuery || "").trim().length < 3) {
            this.state.customers = [];
            return;
        }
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

    openCreateCustomer() {
        this.dialogs.add(FormViewDialog, {
            resModel: "res.partner",
            context: {
                default_customer_rank: 1,
                default_is_company: true,
            },
            title: _t("New Customer"),
            onRecordSaved: async (record) => {
                await this.selectCustomer({ id: record.resId });
            },
        });
    }

    setStep(step) {
        if (step > 1 && !this.hasOrder) {
            return;
        }
        if (step > 2 && !(this.order.lines || []).length) {
            return;
        }
        this.state.step = step;
        this.state.cartDrawerOpen = false;
    }

    toggleCartDrawer() {
        this.state.cartDrawerOpen = !this.state.cartDrawerOpen;
    }

    setMode(mode) {
        this.state.mode = mode;
        if (mode === "browse") {
            this.fetchPriceRange();
            this.searchProducts();
        }
    }

    setCategory(categoryId) {
        // clicking an already-active root collapses it and returns to All
        const newId = categoryId && this.state.activeCategoryId === categoryId ? false : (categoryId || false);
        this.state.activeCategoryId = newId;
        this.state.priceMin = false;
        this.state.priceMax = false;
        this.fetchPriceRange();
        this.searchProducts();
    }

    scheduleProductSearch() {
        clearTimeout(this.productSearchTimer);
        this.productSearchTimer = setTimeout(() => this.searchProducts(), 250);
    }

    schedulePriceSearch() {
        clearTimeout(this.priceFilterTimer);
        this.priceFilterTimer = setTimeout(() => this.searchProducts(), 300);
    }

    setPriceMin(val) {
        const { min, max } = this.state.priceRange;
        const clampedMax = this.state.priceMax !== false ? this.state.priceMax : max;
        this.state.priceMin = Math.max(min, Math.min(Number(val), clampedMax));
        this.schedulePriceSearch();
    }

    setPriceMax(val) {
        const { min, max } = this.state.priceRange;
        const clampedMin = this.state.priceMin !== false ? this.state.priceMin : min;
        this.state.priceMax = Math.max(clampedMin, Math.min(Number(val), max));
        this.schedulePriceSearch();
    }

    resetPriceFilter() {
        this.state.priceMin = false;
        this.state.priceMax = false;
        this.searchProducts();
    }

    async fetchPriceRange() {
        const partnerId = this.state.addingToOrderId
            ? (this.state.viewingOrder?.partner?.id || false)
            : (this.hasOrder ? this.order.partner.id : false);
        if (!partnerId) return;
        const range = await this.call("cc_textile_tablet_get_price_range", [
            partnerId,
            this.state.activeCategoryId || false,
        ]);
        this.state.priceRange = { min: range.min_price, max: range.max_price };
    }

    async searchProducts() {
        const partnerId = this.state.addingToOrderId
            ? (this.state.viewingOrder?.partner?.id || false)
            : (this.hasOrder ? this.order.partner.id : false);
        if (!partnerId) {
            return;
        }
        this.state.products = await this.call("cc_textile_tablet_search_products_for_partner", [
            partnerId,
            this.state.addingToOrderId ? [] : this.cartLinesForServer(),
            this.state.productQuery,
            this.state.activeCategoryId || false,
            36,
            this.state.priceMin !== false ? this.state.priceMin : false,
            this.state.priceMax !== false ? this.state.priceMax : false,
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
        if (this.state.addingToOrderId || this.isConfirmedOrder) {
            await this.addProductToExistingOrder(product, quantity, comboOption);
            return;
        }
        if (!this.canEditOrder) {
            return;
        }
        this.state.busy = true;
        try {
            if (product.has_variants && !comboOption) {
                await this.openQuickAdd(product, 'variant');
                return;
            }
            if (product.is_combo && !comboOption) {
                if (product.is_textile_set) {
                    await this.openQuickAdd(product, 'set');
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

    notesForServer() {
        return {
            discount_type: this.state.notes.discountType,
            discount_value: this.parseNumber(this.state.notes.discountValue, 0),
            remarks: this.state.notes.remarks || "",
        };
    }

    async confirmOrder() {
        // Already submitted — just show the status screen
        if (this.order.requires_approval && this.order.approval_state === "pending") {
            this.state.step = 5;
            return;
        }
        if (!this.canConfirmOrder) {
            return;
        }
        this.state.busy = true;
        try {
            if (this.isConfirmedOrder) {
                // Save notes first, then confirm
                await this.call("cc_textile_tablet_save_notes", [
                    this.order.id,
                    this.notesForServer(),
                ]);
                this.state.order = await this.call("cc_textile_tablet_confirm_order", [
                    this.order.id,
                    this.logisticsForServer(),
                ]);
            } else {
                this.state.order = await this.call("cc_textile_tablet_confirm_order_from_tablet", [
                    this.order.partner.id,
                    this.cartLinesForServer(),
                    this.logisticsForServer(),
                    this.notesForServer(),
                ]);
            }
        } finally {
            this.state.busy = false;
        }
        this.state.step = 5;
    }

    // ── Quick Add (multi-variant / multi-set) ─────────────────────────────────

    async openQuickAdd(product, mode) {
        this.state.quickAddState = {
            open: true, loading: true, mode, product, data: null, filter: {}, quantities: {},
        };
        const rpc = mode === 'variant'
            ? 'cc_textile_tablet_get_template_variant_data'
            : 'cc_textile_tablet_get_set_selector_data';
        const arg = mode === 'variant' ? product.template_id : product.id;
        try {
            const partnerId = this.state.addingToOrderId
            ? this.state.viewingOrder?.partner?.id
            : this.order.partner.id;
        const lines = this.state.addingToOrderId ? [] : this.cartLinesForServer();
        const data = await this.call(rpc, [partnerId, arg, lines]);
            this.state.quickAddState.data = data;
        } finally {
            this.state.quickAddState.loading = false;
        }
    }

    closeQuickAdd() {
        this.state.quickAddState = {
            open: false, loading: false, mode: null, product: null, data: null, filter: {}, quantities: {},
        };
    }

    toggleQuickAddFilter(attrId, valueId) {
        const key = String(attrId);
        const current = this.state.quickAddState.filter[key] || [];
        const idx = current.indexOf(valueId);
        this.state.quickAddState.filter = {
            ...this.state.quickAddState.filter,
            [key]: idx >= 0 ? current.filter((v) => v !== valueId) : [...current, valueId],
        };
    }

    clearQuickAddFilter() {
        this.state.quickAddState.filter = {};
    }

    get filteredQuickAddRows() {
        const { data, filter, mode } = this.state.quickAddState;
        if (!data) return [];
        const rows = mode === 'variant' ? (data.variants || []) : (data.options || []);
        const attrs = data.attributes || [];
        const active = attrs.filter((a) => (filter[String(a.id)] || []).length > 0);
        if (!active.length) return rows;
        return rows.filter((row) =>
            active.every((attr) => (filter[String(attr.id)] || []).includes(row.key[String(attr.id)]))
        );
    }

    getQuickAddQty(id) {
        return this.state.quickAddState.quantities[id] || 0;
    }

    changeQuickAddQty(id, delta) {
        const current = this.getQuickAddQty(id);
        const next = Math.max(0, current + delta);
        this.state.quickAddState.quantities = { ...this.state.quickAddState.quantities, [id]: next };
    }

    onQuickAddQtyInput(id, ev) {
        const val = Math.max(0, parseInt(ev.target.value) || 0);
        this.state.quickAddState.quantities = { ...this.state.quickAddState.quantities, [id]: val };
    }

    get quickAddSummary() {
        const quantities = this.state.quickAddState.quantities;
        const data = this.state.quickAddState.data;
        const mode = this.state.quickAddState.mode;
        if (!data) return { count: 0, total: 0 };
        const allRows = mode === 'variant' ? (data.variants || []) : (data.options || []);
        let count = 0;
        let total = 0;
        for (const row of allRows) {
            const qty = quantities[row.id] || 0;
            if (qty > 0) { count++; total += qty; }
        }
        return { count, total };
    }

    async confirmQuickAdd() {
        const { mode, product, quantities, data } = this.state.quickAddState;
        if (!data) return;
        const allRows = mode === 'variant' ? (data.variants || []) : (data.options || []);
        const toAdd = allRows.filter((row) => (quantities[row.id] || 0) > 0);
        if (!toAdd.length) { this.closeQuickAdd(); return; }

        // When editing a real order, push each item to the server directly
        if (this.isConfirmedOrder || this.state.addingToOrderId) {
            this.state.busy = true;
            this.closeQuickAdd();
            try {
                const orderId = this.state.addingToOrderId || this.order.id;
                let lastPayload = null;
                for (const row of toAdd) {
                    const qty = quantities[row.id];
                    const variantId = mode === 'variant' ? row.id : product.id;
                    const comboItemId = mode === 'set' ? (row.combo_item_id || false) : false;
                    lastPayload = await this.call("cc_textile_tablet_add_product_to_order", [
                        orderId, variantId, qty, comboItemId,
                    ]);
                }
                if (lastPayload) {
                    if (this.state.addingToOrderId) {
                        this.state.viewingOrder = lastPayload;
                    } else {
                        this.state.order = lastPayload;
                    }
                }
                await this.searchProducts();
            } finally {
                this.state.busy = false;
            }
            return;
        }

        const draftLines = [...(this.order.lines || [])];
        for (const row of toAdd) {
            const qty = quantities[row.id];
            const variantId = mode === 'variant' ? row.id : product.id;
            const comboItemId = mode === 'set' ? (row.combo_item_id || false) : false;
            const price = mode === 'variant' ? row.price : row.final_price;
            const existingIdx = draftLines.findIndex(
                (l) => l.product_id === variantId && (l.combo_item_id || false) === comboItemId
            );
            if (existingIdx >= 0) {
                draftLines[existingIdx] = {
                    ...draftLines[existingIdx],
                    quantity: Number(draftLines[existingIdx].quantity || 0) + qty,
                };
            } else {
                const localId = `draft-${this.state.nextLocalLineId++}`;
                draftLines.push({
                    id: localId, local_id: localId,
                    product_id: variantId, combo_item_id: comboItemId,
                    quantity: qty, price_unit: price, price_manually_set: false, discount: 0,
                });
            }
        }
        this.state.order = { ...this.order, lines: draftLines };
        this.closeQuickAdd();
        await this.refreshDraftOrder();
        await this.searchProducts();
    }

    // ── Logistics ─────────────────────────────────────────────────────────────

    initLogisticsFromOrder(order) {
        const defaults = order.logistics_defaults || {};
        this.state.logistics.agent_id = defaults.agent_id || null;
        this.state.logistics.agent_name = defaults.agent_name || "";
        this.state.logistics.agent_mobile = defaults.agent_mobile || "";
        this.state.logistics.transport_id = defaults.transport_id || null;
        this.state.logistics.transport_name = defaults.transport_name || "";
        this.state.logistics.transport_phone = defaults.transport_phone || "";
        this.state.logistics.payment_term_id = defaults.payment_term_id || null;
        if (defaults.agent_name) {
            this.state.logisticsAgentQuery = defaults.agent_name;
        }
        if (defaults.transport_name) {
            this.state.logisticsTransportQuery = defaults.transport_name;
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
        this.state.quickAddState = { open: false, loading: false, mode: null, product: null, data: null, filter: {}, quantities: {} };
        this.state.logistics = { transport_id: null, transport_name: "", transport_phone: "", agent_id: null, agent_name: "", agent_mobile: "", delivery_date: "", payment_term_id: null };
        this.state.notes = { discountType: "percent", discountValue: "", remarks: "" };
        this.state.logisticsTransportQuery = "";
        this.state.logisticsTransportResults = [];
        this.state.logisticsAgentQuery = "";
        this.state.logisticsAgentResults = [];
        this.searchCustomers();
    }

    orderStatusLabel(order) {
        if (order.state === "cancel") return _t("Cancelled");
        if (order.state === "sale" || order.state === "done") return _t("Confirmed");
        return _t("Pending");
    }

    orderStatusClass(order) {
        if (order.state === "cancel") return "is-cancel";
        if (order.state === "sale" || order.state === "done") return "is-confirmed";
        return "is-pending";
    }

    // ── Orders Section ───────────────────────────────────────────────────────

    async setAppSection(section) {
        this.state.appSection = section;
        if (section === "orders") {
            await Promise.all([this.loadOrderKpis(), this.loadOrders()]);
        }
    }

    async loadOrders(page = 1) {
        this.state.ordersList.loading = true;
        this.state.ordersList.page = page;
        try {
            const result = await this.call("cc_textile_tablet_search_orders", [
                this.state.ordersList.query || "",
                this.state.ordersList.statusFilter || false,
                25,
                (page - 1) * 25,
            ]);
            this.state.ordersList.orders = result.orders;
            this.state.ordersList.hasMore = result.has_more;
        } finally {
            this.state.ordersList.loading = false;
        }
    }

    async loadOrderKpis() {
        this.state.ordersList.kpisLoading = true;
        try {
            this.state.ordersList.kpis = await this.call("cc_textile_tablet_get_order_kpis");
        } finally {
            this.state.ordersList.kpisLoading = false;
        }
    }

    scheduleOrderSearch() {
        clearTimeout(this.orderSearchTimer);
        this.orderSearchTimer = setTimeout(() => this.loadOrders(1), 300);
    }

    async setOrderStatusFilter(filter) {
        this.state.ordersList.statusFilter = filter;
        await this.loadOrders(1);
    }

    async goToPage(page) {
        if (page < 1) return;
        if (page > this.state.ordersList.page && !this.state.ordersList.hasMore) return;
        await this.loadOrders(page);
    }

    async openViewingOrder(orderId) {
        this.state.viewingOrder = await this.call("cc_textile_tablet_get_order", [orderId]);
    }

    closeViewingOrder() {
        this.state.viewingOrder = null;
        this.state.addingToOrderId = false;
    }

    async loadOrderIntoFlow(order) {
        this.state.busy = true;
        try {
            const full = order.lines !== undefined
                ? order
                : await this.call("cc_textile_tablet_get_order", [order.id]);
            this.state.order = full;
            this.state.logistics = {
                transport_id: full.transport_id || null,
                transport_name: full.transport_name || "",
                transport_phone: full.transport_phone || "",
                agent_id: full.agent_id || null,
                agent_name: full.agent_name || "",
                agent_mobile: full.agent_mobile || "",
                delivery_date: full.commitment_date || "",
                payment_term_id: full.payment_term_id || null,
            };
            this.state.notes = {
                discountType: "percent",
                discountValue: "",
                remarks: full.remarks || "",
            };
            this.state.logisticsTransportQuery = full.transport_name || "";
            this.state.logisticsTransportResults = [];
            this.state.logisticsAgentQuery = full.agent_name || "";
            this.state.logisticsAgentResults = [];
            this.state.discountType = "percent";
            this.state.discountValue = 0;
            this.state.productQuery = "";
            this.state.activeCategoryId = false;
            this.state.priceMin = false;
            this.state.priceMax = false;
            this.state.viewingOrder = null;
            this.state.addingToOrderId = false;
            this.state.appSection = "new_order";
            this.state.step = 2;
            this.state.mode = "browse";
            this.fetchPriceRange();
            await this.searchProducts();
        } finally {
            this.state.busy = false;
        }
    }

    async addProductToExistingOrder(product, quantity = 1, comboOption = null) {
        this.state.busy = true;
        try {
            if (product.has_variants && !comboOption) {
                await this.openQuickAdd(product, "variant");
                return;
            }
            if (product.is_combo && !comboOption) {
                if (product.is_textile_set) {
                    await this.openQuickAdd(product, "set");
                } else {
                    await this.selectProduct(product);
                }
                return;
            }
            const comboItemId = comboOption?.combo_item_id || false;
            const orderId = this.state.addingToOrderId || this.order.id;
            const updated = await this.call("cc_textile_tablet_add_product_to_order", [
                orderId, product.id, quantity, comboItemId,
            ]);
            // Route result to the right state slot
            if (this.state.addingToOrderId) {
                this.state.viewingOrder = updated;
            } else {
                this.state.order = updated;
            }
            this.notification.add(_t("Product added."), { type: "success" });
            await this.searchProducts();
        } finally {
            this.state.busy = false;
        }
    }

    async confirmViewingOrder() {
        if (!this.state.viewingOrder) return;
        this.state.busy = true;
        try {
            this.state.viewingOrder = await this.call("cc_textile_tablet_approve_order", [
                this.state.viewingOrder.id,
            ]);
            await this.loadOrderKpis();
            await this.loadOrders();
        } finally {
            this.state.busy = false;
        }
    }

    async cancelViewingOrder() {
        if (!this.state.viewingOrder) return;
        this.state.busy = true;
        try {
            this.state.viewingOrder = await this.call("cc_textile_tablet_cancel_order", [
                this.state.viewingOrder.id,
            ]);
            await this.loadOrderKpis();
            await this.loadOrders();
        } finally {
            this.state.busy = false;
        }
    }

    async resetViewingOrderToDraft() {
        if (!this.state.viewingOrder) return;
        this.state.busy = true;
        try {
            this.state.viewingOrder = await this.call("cc_textile_tablet_reset_to_draft", [
                this.state.viewingOrder.id,
            ]);
            await this.loadOrderKpis();
            await this.loadOrders();
        } finally {
            this.state.busy = false;
        }
    }

    openCopyModal(order) {
        this.state.copyModalOrder = order;
    }

    closeCopyModal() {
        this.state.copyModalOrder = null;
    }

    async copyOrder(partnerId = false) {
        if (!this.state.copyModalOrder) return;
        this.state.busy = true;
        try {
            const newOrder = await this.call("cc_textile_tablet_copy_order", [
                this.state.copyModalOrder.id,
                partnerId || false,
            ]);
            this.state.copyModalOrder = null;
            this.notification.add(_t("Order copied. You can now edit and confirm it."), { type: "success" });
            await this.loadOrderIntoFlow(newOrder);
        } finally {
            this.state.busy = false;
        }
    }

    async copyOrderForCustomer(customer) {
        await this.copyOrder(customer.id);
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
