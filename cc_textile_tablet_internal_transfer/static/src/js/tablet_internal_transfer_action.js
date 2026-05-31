/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { Component, onWillStart, useState } from "@odoo/owl";

export class TabletInternalTransferAction extends Component {
    static template = "cc_textile_tablet_internal_transfer.Action";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.isBarcodeSupported = isBarcodeScannerSupported();

        this.state = useState({
            loading: true,
            saving: false,
            loadError: "",
            appSection: "new_transfer",

            // ── New transfer flow ──────────────────────────────────────────
            step: "from_to",
            user: {},
            locations: [],
            categories: [],
            srcLocationId: "",
            destLocationId: "",
            mode: "browse",
            activeCategoryId: false,
            productQuery: "",
            products: [],
            productSearchDone: false,
            selectedProduct: null,
            scanBarcodeValue: "",
            scanQuantity: 1,
            lines: [],
            note: "",
            submittedTransfer: null,
            showSummary: false,
            cartDrawerOpen: false,

            // ── Variant / set picker popup ────────────────────────────────
            quickAddState: {
                open: false,
                loading: false,
                mode: null,       // 'variant' | 'set'
                product: null,
                data: null,
                filter: {},
                quantities: {},
            },

            // ── Transfers list ─────────────────────────────────────────────
            transfersList: {
                loading: false,
                transfers: [],
                query: "",
                statusFilter: null,
                page: 1,
                hasMore: false,
                kpis: { total: 0, ready: 0, done: 0, cancelled: 0 },
            },

            // ── Transfer detail / edit ─────────────────────────────────────
            viewingTransfer: null,
            editMode: false,
            editLines: [],
            editNote: "",
            editProductQuery: "",
            editProducts: [],
            editSelectedProduct: null,
            editScanQty: 1,
            editScanValue: "",
        });

        this._searchTimer = null;

        onWillStart(async () => {
            await this.loadData();
        });
    }

    // ── Bootstrap ─────────────────────────────────────────────────────────────

    async loadData() {
        this.state.loading = true;
        this.state.loadError = "";
        try {
            const bootstrap = await this.call("cc_textile_tablet_transfer_bootstrap", []);
            this.state.user = bootstrap.user || {};
            this.state.locations = bootstrap.locations || [];
            this.state.categories = bootstrap.categories || [];
        } catch (e) {
            this.state.loadError = e.data?.message || e.message || _t("Could not load.");
        } finally {
            this.state.loading = false;
        }
    }

    // ── RPC helper ────────────────────────────────────────────────────────────

    async call(method, args = [], kwargs = {}) {
        try {
            return await this.orm.call("stock.picking", method, args, kwargs);
        } catch (e) {
            const msg = e.data?.message || e.message || _t("Something went wrong.");
            this.notification.add(msg, { type: "danger" });
            throw e;
        }
    }

    // ── Section switching ─────────────────────────────────────────────────────

    async setAppSection(section) {
        this.state.appSection = section;
        if (section === "transfers") {
            this.state.viewingTransfer = null;
            this.state.editMode = false;
            await Promise.all([this.loadTransfers(1), this.loadKpis()]);
        }
    }

    // ── Stepper helpers ───────────────────────────────────────────────────────

    get newTransferSteps() {
        return [
            { key: "from_to",  label: _t("Warehouses"), sublabel: _t("Select from / to") },
            { key: "products", label: _t("Products"),   sublabel: _t("Scan or search") },
            { key: "review",   label: _t("Confirm"),    sublabel: _t("Review & send") },
        ];
    }

    isStepDone(key) {
        const order = ["from_to", "products", "review", "complete"];
        return order.indexOf(this.state.step) > order.indexOf(key);
    }

    canActivateStep(key) {
        if (key === "from_to") return true;
        if (key === "products") return this.canProceedToProducts;
        if (key === "review") return this.canProceedToProducts && this.state.lines.length > 0;
        return false;
    }

    setStep(step) {
        if (!this.canActivateStep(step)) return;
        this.state.step = step;
        this.state.cartDrawerOpen = false;
        if (step === "products" && this.state.mode === "browse") {
            this.searchProducts();
        }
    }

    // ── Location computed ─────────────────────────────────────────────────────

    get srcLocation() {
        return this.state.locations.find(
            (l) => String(l.id) === String(this.state.srcLocationId)
        ) || null;
    }

    get destLocation() {
        return this.state.locations.find(
            (l) => String(l.id) === String(this.state.destLocationId)
        ) || null;
    }

    get isSameLocation() {
        return (
            this.state.srcLocationId &&
            this.state.destLocationId &&
            this.state.srcLocationId === this.state.destLocationId
        );
    }

    get canProceedToProducts() {
        return (
            this.state.srcLocationId &&
            this.state.destLocationId &&
            this.state.srcLocationId !== this.state.destLocationId
        );
    }

    onSrcLocationChange(ev) {
        this.state.srcLocationId = ev.target.value;
        this.state.products = [];
        this.state.productSearchDone = false;
        this.state.selectedProduct = null;
    }

    onDestLocationChange(ev) {
        this.state.destLocationId = ev.target.value;
    }

    // ── Category ──────────────────────────────────────────────────────────────

    get categoryGroups() {
        const all = this.state.categories;
        const roots = all.filter((c) => !c.parent_id);
        const activeId = this.state.activeCategoryId;
        const activeCategory = all.find((c) => c.id === activeId);
        const expandedRootId = activeCategory
            ? activeCategory.parent_id || activeCategory.id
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

    setMode(mode) {
        this.state.mode = mode;
        if (mode === "browse") {
            this.searchProducts();
        } else {
            this.state.products = [];
            this.state.productSearchDone = false;
        }
    }

    setCategory(categoryId) {
        const newId =
            categoryId && this.state.activeCategoryId === categoryId
                ? false
                : categoryId || false;
        this.state.activeCategoryId = newId;
        this.searchProducts();
    }

    // ── Product search ────────────────────────────────────────────────────────

    get srcLocationIdForSearch() {
        return this.state.srcLocationId ? parseInt(this.state.srcLocationId) : false;
    }

    async searchProducts() {
        if (!this.srcLocationIdForSearch) return;
        this.state.productSearchDone = false;
        try {
            this.state.products = await this.call(
                "cc_textile_tablet_transfer_search_products",
                [
                    this.srcLocationIdForSearch,
                    this.state.productQuery,
                    this.state.activeCategoryId || false,
                    30,
                ]
            );
        } finally {
            this.state.productSearchDone = true;
        }
    }

    onProductQueryKeydown(ev) {
        if (ev.key === "Enter") this.searchProducts();
    }

    scheduleProductSearch() {
        clearTimeout(this._productSearchTimer);
        this._productSearchTimer = setTimeout(() => this.searchProducts(), 250);
    }

    // ── Barcode scan ──────────────────────────────────────────────────────────

    async openMobileScanner() {
        try {
            const barcode = await scanBarcode(this.env, "environment");
            if (barcode) {
                this.state.scanBarcodeValue = barcode;
                await this.scanManualBarcode();
            }
        } catch (_e) {
            // user cancelled scan
        }
    }

    onBarcodeKeydown(ev) {
        if (ev.key === "Enter") this.scanManualBarcode();
    }

    async scanManualBarcode() {
        if (!this.state.scanBarcodeValue) return;
        const product = await this.call("cc_textile_tablet_transfer_scan_barcode", [
            this.srcLocationIdForSearch,
            this.state.scanBarcodeValue,
        ]);
        if (product) {
            this.state.selectedProduct = product;
            this.state.scanQuantity = 1;
            this.state.scanBarcodeValue = "";
            this.state.products = [];
        }
    }

    // ── Product selection & qty ───────────────────────────────────────────────

    addProduct(product) {
        if (product.is_set) {
            this.openSetSelector(product);
        } else if (product.has_variants) {
            this.openQuickAdd(product);
        } else {
            this.selectProduct(product);
        }
    }

    selectProduct(product) {
        this.state.selectedProduct = product;
        this.state.scanQuantity = 1;
    }

    get canAddProduct() {
        return this.state.selectedProduct && Number(this.state.scanQuantity) > 0;
    }

    get totalQuantity() {
        return this.state.lines.reduce((s, l) => s + Number(l.quantity), 0);
    }

    incrementQuantity() {
        this.state.scanQuantity = Math.max(0.001, Number(this.state.scanQuantity) + 1);
    }

    decrementQuantity() {
        this.state.scanQuantity = Math.max(0.001, Number(this.state.scanQuantity) - 1);
    }

    _mergeLineIntoCart(productId, name, uomName, qty) {
        const existing = this.state.lines.find((l) => l.product_id === productId);
        if (existing) {
            existing.quantity = Number(existing.quantity) + Number(qty);
        } else {
            this.state.lines.push({ product_id: productId, name, uom_name: uomName, quantity: Number(qty) });
        }
    }

    addProductToList() {
        if (!this.canAddProduct) return;
        this._mergeLineIntoCart(
            this.state.selectedProduct.id,
            this.state.selectedProduct.name,
            this.state.selectedProduct.uom_name,
            this.state.scanQuantity
        );
        this.state.selectedProduct = null;
        this.state.scanBarcodeValue = "";
        this.state.scanQuantity = 1;
        // Refresh grid to update available_qty — do NOT clear products
        this.searchProducts();
    }

    removeProduct(index) {
        this.state.lines.splice(index, 1);
        if (!this.state.lines.length) this.state.cartDrawerOpen = false;
    }

    drawerIncrement(index) {
        this.state.lines[index].quantity = Number(this.state.lines[index].quantity) + 1;
    }

    drawerDecrement(index) {
        const qty = Number(this.state.lines[index].quantity) - 1;
        if (qty <= 0) {
            this.state.lines.splice(index, 1);
            if (!this.state.lines.length) this.state.cartDrawerOpen = false;
        } else {
            this.state.lines[index].quantity = qty;
        }
    }

    // ── Variant picker popup ──────────────────────────────────────────────────

    async openQuickAdd(product) {
        this.state.quickAddState = {
            open: true, loading: true, mode: "variant", product, data: null, filter: {}, quantities: {},
        };
        try {
            const data = await this.call("cc_textile_tablet_transfer_get_variant_data", [
                this.srcLocationIdForSearch,
                product.template_id,
            ]);
            this.state.quickAddState.data = data;
        } finally {
            this.state.quickAddState.loading = false;
        }
    }

    async openSetSelector(product) {
        this.state.quickAddState = {
            open: true, loading: true, mode: "set", product, data: null, filter: {}, quantities: {},
        };
        try {
            const data = await this.call("cc_textile_tablet_transfer_get_set_data", [
                this.srcLocationIdForSearch,
                product.id,
            ]);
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

    get filteredQuickAddRows() {
        const { data, filter } = this.state.quickAddState;
        if (!data) return [];
        const rows = data.variants || [];
        const attrs = data.attributes || [];
        const active = attrs.filter((a) => (filter[String(a.id)] || []).length > 0);
        if (!active.length) return rows;
        return rows.filter((row) =>
            active.every((attr) =>
                (filter[String(attr.id)] || []).includes(row.key[String(attr.id)])
            )
        );
    }

    get quickAddSummary() {
        const quantities = this.state.quickAddState.quantities;
        let count = 0;
        let total = 0;
        for (const qty of Object.values(quantities)) {
            if (qty > 0) { count++; total += qty; }
        }
        return { count, total };
    }

    isQuickAddFilterActive(attrId, valueId) {
        return (this.state.quickAddState.filter[String(attrId)] || []).includes(valueId);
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

    getQuickAddQty(id) {
        return this.state.quickAddState.quantities[id] || 0;
    }

    getQuickAddMax(id) {
        const rows = this.state.quickAddState.data?.variants || [];
        const row = rows.find((r) => r.id === id);
        return row ? (row.available_qty || 0) : 0;
    }

    changeQuickAddQty(id, delta) {
        const max = this.getQuickAddMax(id);
        const next = Math.min(max, Math.max(0, (this.getQuickAddQty(id)) + delta));
        this.state.quickAddState.quantities = { ...this.state.quickAddState.quantities, [id]: next };
    }

    onQuickAddQtyInput(id, ev) {
        const max = this.getQuickAddMax(id);
        const val = Math.min(max, Math.max(0, parseInt(ev.target.value) || 0));
        ev.target.value = val;
        this.state.quickAddState.quantities = { ...this.state.quickAddState.quantities, [id]: val };
    }

    async confirmQuickAdd() {
        const { data, quantities, mode } = this.state.quickAddState;
        if (!data) return;
        const toAdd = (data.variants || []).filter((r) => (quantities[r.id] || 0) > 0);
        if (!toAdd.length) { this.closeQuickAdd(); return; }
        for (const row of toAdd) {
            // Sets: stock.move uses the kit product (row.product_id), not the combo parent
            // Variants: stock.move uses the variant itself (row.id)
            const productId = mode === "set" ? row.product_id : row.id;
            this._mergeLineIntoCart(productId, row.name, row.uom_name, quantities[row.id]);
        }
        this.closeQuickAdd();
        this.searchProducts();
    }

    // ── Submit new transfer ───────────────────────────────────────────────────

    async submitTransfer() {
        if (this.state.saving) return;
        this.state.saving = true;
        try {
            const result = await this.call("cc_textile_tablet_transfer_create", [
                {
                    src_location_id: parseInt(this.state.srcLocationId),
                    dest_location_id: parseInt(this.state.destLocationId),
                    note: this.state.note,
                    lines: this.state.lines.map((l) => ({
                        product_id: l.product_id,
                        quantity: l.quantity,
                    })),
                },
            ]);
            this.state.submittedTransfer = result;
            this.state.step = "complete";
        } finally {
            this.state.saving = false;
        }
    }

    toggleCartDrawer() {
        this.state.cartDrawerOpen = !this.state.cartDrawerOpen;
    }

    formatQty(qty) {
        if (qty === null || qty === undefined) return "0";
        return Number(qty % 1 === 0 ? qty : qty.toFixed(2)).toString();
    }

    startNewTransfer() {
        this.state.step = "from_to";
        this.state.srcLocationId = "";
        this.state.destLocationId = "";
        this.state.mode = "browse";
        this.state.activeCategoryId = false;
        this.state.cartDrawerOpen = false;
        this.state.quickAddState = { open: false, loading: false, mode: null, product: null, data: null, filter: {}, quantities: {} };
        this.state.products = [];
        this.state.productSearchDone = false;
        this.state.selectedProduct = null;
        this.state.scanBarcodeValue = "";
        this.state.scanQuantity = 1;
        this.state.lines = [];
        this.state.note = "";
        this.state.submittedTransfer = null;
    }

    // ── Transfers list ────────────────────────────────────────────────────────

    async loadTransfers(page = 1) {
        this.state.transfersList.loading = true;
        this.state.transfersList.page = page;
        try {
            const result = await this.call("cc_textile_tablet_transfer_search", [
                this.state.transfersList.query || "",
                this.state.transfersList.statusFilter || false,
                20,
                (page - 1) * 20,
            ]);
            this.state.transfersList.transfers = result.transfers || [];
            this.state.transfersList.hasMore = result.has_more || false;
        } finally {
            this.state.transfersList.loading = false;
        }
    }

    async loadKpis() {
        const kpis = await this.call("cc_textile_tablet_transfer_get_kpis", []);
        this.state.transfersList.kpis = kpis || { total: 0, ready: 0, done: 0, cancelled: 0 };
    }

    setStatusFilter(filter) {
        this.state.transfersList.statusFilter = filter;
        this.loadTransfers(1);
    }

    scheduleTransferSearch() {
        clearTimeout(this._searchTimer);
        this._searchTimer = setTimeout(() => this.loadTransfers(1), 350);
    }

    goToPage(page) {
        if (page < 1) return;
        if (page > this.state.transfersList.page && !this.state.transfersList.hasMore) return;
        this.loadTransfers(page);
    }

    // ── Transfer detail ───────────────────────────────────────────────────────

    async openTransfer(pickingId) {
        const transfer = await this.call("cc_textile_tablet_transfer_get", [pickingId]);
        this.state.viewingTransfer = transfer;
        this.state.editMode = false;
    }

    closeTransfer() {
        this.state.viewingTransfer = null;
        this.state.editMode = false;
    }

    async validateTransfer() {
        if (this.state.saving) return;
        this.state.saving = true;
        try {
            const updated = await this.call("cc_textile_tablet_transfer_validate", [
                this.state.viewingTransfer.id,
            ]);
            this.state.viewingTransfer = updated;
            this.loadKpis();
        } finally {
            this.state.saving = false;
        }
    }

    async cancelTransfer() {
        if (this.state.saving) return;
        this.state.saving = true;
        try {
            const updated = await this.call("cc_textile_tablet_transfer_cancel", [
                this.state.viewingTransfer.id,
            ]);
            this.state.viewingTransfer = updated;
            this.loadKpis();
        } finally {
            this.state.saving = false;
        }
    }

    // ── Edit mode ─────────────────────────────────────────────────────────────

    enterEditMode() {
        this.state.editLines = (this.state.viewingTransfer.lines || []).map((l) => ({
            ...l,
            quantity: l.quantity,
        }));
        this.state.editNote = this.state.viewingTransfer.note || "";
        this.state.editProducts = [];
        this.state.editSelectedProduct = null;
        this.state.editScanQty = 1;
        this.state.editScanValue = "";
        this.state.editProductQuery = "";
        this.state.editMode = true;
    }

    exitEditMode() {
        this.state.editMode = false;
        this.state.editLines = [];
        this.state.editProducts = [];
        this.state.editSelectedProduct = null;
    }

    async editSearchProducts() {
        const locId = this.state.viewingTransfer
            ? this.state.viewingTransfer.src_location_id
            : false;
        this.state.editProducts = await this.call(
            "cc_textile_tablet_transfer_search_products",
            [locId, this.state.editProductQuery, false, 15]
        );
    }

    onEditQueryKeydown(ev) {
        if (ev.key === "Enter") this.editSearchProducts();
    }

    async openEditScanner() {
        try {
            const barcode = await scanBarcode(this.env, "environment");
            if (barcode) {
                this.state.editScanValue = barcode;
                await this.editScanBarcode();
            }
        } catch (_e) {
            // cancelled
        }
    }

    onEditBarcodeKeydown(ev) {
        if (ev.key === "Enter") this.editScanBarcode();
    }

    async editScanBarcode() {
        if (!this.state.editScanValue) return;
        const locId = this.state.viewingTransfer
            ? this.state.viewingTransfer.src_location_id
            : false;
        const product = await this.call("cc_textile_tablet_transfer_scan_barcode", [
            locId,
            this.state.editScanValue,
        ]);
        if (product) {
            this.editSelectProduct(product);
            this.state.editScanValue = "";
        }
    }

    editSelectProduct(product) {
        this.state.editSelectedProduct = product;
        this.state.editScanQty = 1;
    }

    editIncrementQty() {
        this.state.editScanQty = Math.max(0.001, Number(this.state.editScanQty) + 1);
    }

    editDecrementQty() {
        this.state.editScanQty = Math.max(0.001, Number(this.state.editScanQty) - 1);
    }

    editIncrementLineQty(index) {
        this.state.editLines[index].quantity = Math.max(
            0.001,
            Number(this.state.editLines[index].quantity) + 1
        );
    }

    editDecrementLineQty(index) {
        this.state.editLines[index].quantity = Math.max(
            0.001,
            Number(this.state.editLines[index].quantity) - 1
        );
    }

    editAddProduct() {
        if (!this.state.editSelectedProduct || Number(this.state.editScanQty) <= 0) return;
        const existing = this.state.editLines.find(
            (l) => l.product_id === this.state.editSelectedProduct.id
        );
        if (existing) {
            existing.quantity = Number(existing.quantity) + Number(this.state.editScanQty);
        } else {
            this.state.editLines.push({
                product_id: this.state.editSelectedProduct.id,
                name: this.state.editSelectedProduct.name,
                uom_name: this.state.editSelectedProduct.uom_name,
                quantity: Number(this.state.editScanQty),
            });
        }
        this.state.editSelectedProduct = null;
        this.state.editScanQty = 1;
        this.state.editProducts = [];
        this.state.editProductQuery = "";
        this.state.editScanValue = "";
    }

    editRemoveLine(index) {
        this.state.editLines.splice(index, 1);
    }

    async saveEdit() {
        if (this.state.saving || !this.state.editLines.length) return;
        this.state.saving = true;
        try {
            const updated = await this.call("cc_textile_tablet_transfer_update", [
                this.state.viewingTransfer.id,
                this.state.editLines.map((l) => ({
                    product_id: l.product_id,
                    quantity: l.quantity,
                })),
                this.state.editNote,
            ]);
            this.state.viewingTransfer = updated;
            this.exitEditMode();
        } finally {
            this.state.saving = false;
        }
    }

}


registry
    .category("actions")
    .add("cc_textile_tablet_internal_transfer.action", TabletInternalTransferAction);
