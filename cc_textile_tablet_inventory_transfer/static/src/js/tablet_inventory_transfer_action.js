/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { checkFileSize } from "@web/core/utils/files";
import { useService } from "@web/core/utils/hooks";
import { getDataURLFromFile } from "@web/core/utils/urls";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { Component, onWillStart, useState } from "@odoo/owl";

export class TabletInventoryTransferAction extends Component {
    static template = "cc_textile_tablet_inventory_transfer.Action";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        const actionContext = this.props.action?.context || {};
        this._linkedSaleOrderId = actionContext.default_sale_order_id || false;

        this.state = useState({
            loading: true,
            saving: false,
            appSection: "new",   // "new" | "entries"
            step: "vendor",
            user: {},
            warehouse: {},
            vendorQuery: "",
            vendors: [],
            selectedVendor: null,
            showVendorForm: false,
            loadError: "",
            newVendor: {
                name: "",
                phone: "",
                mobile: "",
                city: "",
                state: "",
            },
            item: this._emptyItem(),
            lines: [],
            note: "",
            tabletToken: this._newTabletToken(),
            submittedEntry: null,
            showSummary: false,
            previewPhoto: null,
            colors: [],
            sizes: [],
            colorAttributeId: false,
            sizeAttributeId: false,
            entriesList: {
                entries: [],
                loading: false,
                hasMore: false,
                query: "",
                page: 1,
            },
            viewingEntry: null,
            addingToEntry: null,     // entry being updated (full payload, has .lines)
            editingLine: null,       // null = adding new; or existing line payload = editing
            editSummaryExpanded: false,  // bottom summary panel open/closed
            editStep: "items",       // "items" | "review" | "done"
            editDoneResult: null,    // entry payload stored after successful submitAdditionalLines
        });

        onWillStart(async () => {
            await this.loadData();
        });
    }

    async loadData() {
        this.state.loading = true;
        this.state.loadError = "";
        try {
            const bootstrap = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_inward_bootstrap",
                []
            );
            this.state.user = bootstrap.user || {};
            this.state.warehouse = bootstrap.warehouse || {};
            this.state.colors = bootstrap.colors || [];
            this.state.sizes = bootstrap.sizes || [];
            this.state.colorAttributeId = bootstrap.color_attribute_id || false;
            this.state.sizeAttributeId = bootstrap.size_attribute_id || false;
            await this.searchVendors({ notify: false });
        } catch (error) {
            this.state.loadError = error.data?.message || error.message || _t("Could not load tablet entry.");
        } finally {
            this.state.loading = false;
        }
    }

    get steps() {
        return [
            { key: "vendor", label: _t("Vendor"), sublabel: _t("Select dealer") },
            { key: "items", label: _t("Items"), sublabel: _t("Add manual items") },
            { key: "review", label: _t("Review"), sublabel: _t("Check entry") },
            { key: "complete", label: _t("Complete"), sublabel: _t("Submitted") },
        ];
    }

    get currentStepIndex() {
        return this.steps.findIndex((step) => step.key === this.state.step);
    }

    get totalQuantity() {
        return this.state.lines.reduce((total, line) => total + Number(line.quantity || 0), 0);
    }

    get photoCount() {
        return this.state.lines.reduce((total, line) => total + line.photos.length, 0);
    }

    get canAddItem() {
        const base = (
            this.state.item.description.trim()
            && Number(this.state.item.quantity || 0) > 0
            && this.state.item.unit
            && (this.state.item.unit !== "other" || (this.state.item.unit_text || "").trim())
        );
        if (this.state.editingLine) {
            // Editing an existing server line: photos already saved, new ones optional
            return base && !this.state.saving;
        }
        return base && this.state.item.photos.length > 0;
    }

    get showSubQty() {
        return this.state.item.unit !== "pcs";
    }

    get unitOptions() {
        return [["pcs", "Pcs"], ["set", "Set"], ["bundle", "Bundle"], ["other", "Others"]];
    }

    get itemUnitLabel() {
        const unit = this.state.item.unit;
        if (unit === "other") {
            return (this.state.item.unit_text || "").trim() || _t("Unit");
        }
        const match = this.unitOptions.find((opt) => opt[0] === unit);
        return match ? match[1] : unit;
    }

    get itemTotalPcsHint() {
        if (!this.showSubQty) {
            return "";
        }
        const qty = Number(this.state.item.quantity || 0);
        const subQty = Number(this.state.item.sub_qty || 0);
        if (qty <= 0 || subQty <= 0) {
            return "";
        }
        const subUnit = (this.state.item.sub_unit || "pcs").trim() || "pcs";
        const label = this.itemUnitLabel;
        return `≈ ${qty} ${label}${qty > 1 ? "s" : ""} × ${subQty} ${subUnit} = ${qty * subQty} ${subUnit}`;
    }

    setItemUnit(unit) {
        this.state.item.unit = unit;
        this.syncCombinationRows();
    }

    onUnitSelectChange(ev) {
        this.setItemUnit(ev.target.value);
    }

    get filteredColors() {
        const q = (this.state.item.colorQuery || "").toLowerCase().trim();
        if (!q) return this.state.colors;
        return this.state.colors.filter((c) => c.name.toLowerCase().includes(q));
    }

    get filteredSizes() {
        const q = (this.state.item.sizeQuery || "").toLowerCase().trim();
        if (!q) return this.state.sizes;
        return this.state.sizes.filter((s) => s.name.toLowerCase().includes(q));
    }

    get exactColorMatch() {
        const q = (this.state.item.colorQuery || "").toLowerCase().trim();
        return this.state.colors.some((c) => c.name.toLowerCase() === q);
    }

    get exactSizeMatch() {
        const q = (this.state.item.sizeQuery || "").toLowerCase().trim();
        return this.state.sizes.some((s) => s.name.toLowerCase() === q);
    }

    get combinationRows() {
        if (this.state.item.unit === "pcs") return [];
        const colors = this.state.item.color_ids;
        const sizes = this.state.item.size_ids;
        if (!colors.length && !sizes.length) return [];
        if (colors.length && !sizes.length) {
            return colors.map((c) => ({ key: `c${c.id}`, color: c, size: null }));
        }
        if (!colors.length && sizes.length) {
            return sizes.map((s) => ({ key: `s${s.id}`, color: null, size: s }));
        }
        const rows = [];
        for (const c of colors) {
            for (const s of sizes) {
                rows.push({ key: `c${c.id}_s${s.id}`, color: c, size: s });
            }
        }
        return rows;
    }

    syncCombinationRows() {
        const rows = this.combinationRows;
        const validKeys = new Set(rows.map((r) => r.key));
        const current = this.state.item.combination_qtys;
        for (const key of Object.keys(current)) {
            if (!validKeys.has(key)) delete current[key];
        }
        for (const row of rows) {
            if (!(row.key in current)) current[row.key] = 0;
        }
    }

    closeAllDropdowns() {
        this.state.item.colorDropdownOpen = false;
        this.state.item.sizeDropdownOpen = false;
    }

    toggleColorDropdown() {
        this.state.item.colorDropdownOpen = !this.state.item.colorDropdownOpen;
        if (this.state.item.colorDropdownOpen) {
            this.state.item.sizeDropdownOpen = false;
        }
    }

    toggleSizeDropdown() {
        this.state.item.sizeDropdownOpen = !this.state.item.sizeDropdownOpen;
        if (this.state.item.sizeDropdownOpen) {
            this.state.item.colorDropdownOpen = false;
        }
    }

    setCombinationQty(key, value) {
        const qty = Math.max(0, Math.floor(Number(value) || 0));
        this.state.item.combination_qtys[key] = qty;
    }

    incrementCombinationQty(key) {
        this.state.item.combination_qtys[key] = (this.state.item.combination_qtys[key] || 0) + 1;
    }

    decrementCombinationQty(key) {
        this.state.item.combination_qtys[key] = Math.max(0, (this.state.item.combination_qtys[key] || 0) - 1);
    }

    buildCombinationPayload() {
        const rows = this.combinationRows;
        return rows.map((row) => {
            const entry = { qty: this.state.item.combination_qtys[row.key] || 0 };
            if (row.color) { entry.color_id = row.color.id; entry.color_name = row.color.name; }
            if (row.size) { entry.size_id = row.size.id; entry.size_name = row.size.name; }
            return entry;
        });
    }

    isColorSelected(colorId) {
        return this.state.item.color_ids.some((c) => c.id === colorId);
    }

    isSizeSelected(sizeId) {
        return this.state.item.size_ids.some((s) => s.id === sizeId);
    }

    get canCreateVendor() {
        return (
            this.state.newVendor.name.trim()
            && (this.state.newVendor.phone.trim() || this.state.newVendor.city.trim())
            && !this.state.saving
        );
    }

    get canSubmit() {
        return (
            this.state.selectedVendor
            && this.state.lines.length
            && !this.hasIncompleteLines
            && !this.state.saving
        );
    }

    get hasIncompleteLines() {
        return this.state.lines.some((line) => !line.unit || !line.photos.length);
    }

    get entryStatus() {
        if (!this.state.selectedVendor) {
            return { label: _t("Vendor missing"), className: "is-submitted" };
        }
        if (!this.state.lines.length) {
            return { label: _t("No items"), className: "is-submitted" };
        }
        if (this.hasIncompleteLines) {
            return { label: _t("Details missing"), className: "is-submitted" };
        }
        return { label: _t("Ready to submit"), className: "is-done" };
    }

    compactJoin(values, separator = " · ", fallback = "-") {
        const text = values
            .map((value) => (value || "").toString().trim())
            .filter((value) => value)
            .join(separator);
        return text || fallback;
    }

    vendorLocation(vendor) {
        return this.compactJoin([vendor?.city, vendor?.state], ", ");
    }

    vendorContact(vendor) {
        return this.compactJoin([vendor?.phone, vendor?.city, vendor?.state]);
    }

    _emptyItem() {
        return {
            description: "",
            quantity: 1,
            unit: "pcs",
            unit_text: "",
            sub_qty: 1,
            sub_unit: "pcs",
            color_ids: [],
            colorQuery: "",
            colorDropdownOpen: false,
            size_ids: [],
            sizeQuery: "",
            sizeDropdownOpen: false,
            combination_qtys: {},
            notes: "",
            photos: [],
        };
    }

    _newTabletToken() {
        return `tablet-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    }

    stepState(stepKey) {
        const index = this.steps.findIndex((step) => step.key === stepKey);
        if (index < this.currentStepIndex) {
            return "done";
        }
        return stepKey === this.state.step ? "active" : "todo";
    }

    setStep(step) {
        if (step === "items" && !this.state.selectedVendor) {
            this.notification.add(_t("Select a vendor first."), { type: "warning" });
            return;
        }
        if (step === "review" && (!this.state.selectedVendor || !this.state.lines.length)) {
            this.notification.add(_t("Select a vendor and add at least one item first."), { type: "warning" });
            return;
        }
        if (step === "review" && this.hasIncompleteLines) {
            this.notification.add(_t("Every item needs a unit and photo before review."), { type: "warning" });
            return;
        }
        this.state.step = step;
        this.state.showSummary = false;
    }

    async searchVendors(options = {}) {
        const notify = options.notify !== false;
        try {
            this.state.vendors = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_search_vendors",
                [this.state.vendorQuery]
            );
            if (!this.state.vendors.length && this.state.vendorQuery && !this.state.newVendor.name) {
                this.state.newVendor.name = this.state.vendorQuery;
            }
        } catch (error) {
            if (!notify) {
                throw error;
            }
            this.notification.add(error.data?.message || error.message || _t("Could not search vendors."), {
                type: "danger",
            });
        }
    }

    onVendorSearchKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.searchVendors();
        }
    }

    selectVendor(vendor) {
        this.state.selectedVendor = vendor;
        this.state.showVendorForm = false;
        this.state.step = "items";
    }

    async createVendor() {
        if (!this.canCreateVendor) {
            this.notification.add(_t("Enter a vendor name plus phone or city."), { type: "warning" });
            return;
        }
        try {
            const vendor = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_create_vendor",
                [this.state.newVendor]
            );
            this.state.selectedVendor = vendor;
            this.state.showVendorForm = false;
            this.state.newVendor = { name: "", phone: "", mobile: "", city: "", state: "" };
            this.state.step = "items";
            await this.searchVendors();
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        }
    }

    incrementQuantity() {
        this.state.item.quantity = Number(this.state.item.quantity || 0) + 1;
    }

    decrementQuantity() {
        this.state.item.quantity = Math.max(Number(this.state.item.quantity || 1) - 1, 1);
    }

    addPhoto(file) {
        if (file.type && !file.type.startsWith("image/")) {
            this.notification.add(_t("Only image files can be attached."), { type: "warning" });
            return;
        }
        this.state.item.photos.push({
            name: file.name,
            type: file.type || "image/jpeg",
            data: file.data,
            preview: `data:${file.type || "image/jpeg"};base64,${file.data}`,
        });
    }

    async addPhotosFromInput(ev) {
        const files = [...(ev.target.files || [])];
        for (const file of files) {
            if (!file.type || !file.type.startsWith("image/")) {
                this.notification.add(_t("Only image files can be attached."), { type: "warning" });
                continue;
            }
            if (!checkFileSize(file.size, this.notification)) {
                continue;
            }
            const data = await getDataURLFromFile(file);
            this.addPhoto({
                name: file.name,
                size: file.size,
                type: file.type,
                data: data.split(",")[1],
            });
        }
        ev.target.value = null;
    }

    removePhoto(index) {
        this.state.item.photos.splice(index, 1);
    }

    openPhotoPreview(photo, title = "") {
        if (!photo) {
            return;
        }
        this.state.previewPhoto = {
            src: photo.preview || photo.url || "",
            name: title || photo.name || _t("Item photo"),
        };
    }

    closePhotoPreview() {
        this.state.previewPhoto = null;
    }

    addItem() {
        if (this.state.editingLine) {
            this.saveEditedLine();
            return;
        }
        if (!this.canAddItem) {
            this.notification.add(_t("Enter a description, quantity, and at least one photo."), { type: "warning" });
            return;
        }
        this.state.lines.push({
            description: this.state.item.description.trim(),
            quantity: Number(this.state.item.quantity || 0),
            unit: this.state.item.unit || "pcs",
            unit_text: this.state.item.unit === "other" ? (this.state.item.unit_text || "").trim() : "",
            unit_label: this.itemUnitLabel,
            sub_qty: this.showSubQty ? Number(this.state.item.sub_qty || 0) : 0,
            sub_unit: this.showSubQty ? (this.state.item.sub_unit || "").trim() : "",
            color_ids: [...this.state.item.color_ids],
            size_ids: [...this.state.item.size_ids],
            combination_qtys: this.buildCombinationPayload(),
            notes: this.state.item.notes.trim(),
            photos: [...this.state.item.photos],
        });
        this.state.item = this._emptyItem();
    }

    editItem(index) {
        const line = this.state.lines[index];
        const combinationQtys = {};
        for (const combo of (line.combination_qtys || [])) {
            const key = combo.color_id && combo.size_id
                ? `c${combo.color_id}_s${combo.size_id}`
                : combo.color_id ? `c${combo.color_id}` : `s${combo.size_id}`;
            combinationQtys[key] = combo.qty || 0;
        }
        this.state.item = {
            description: line.description,
            quantity: line.quantity,
            unit: line.unit || "pcs",
            unit_text: line.unit_text || "",
            sub_qty: line.sub_qty || 1,
            sub_unit: line.sub_unit || "pcs",
            color_ids: [...(line.color_ids || [])],
            colorQuery: "",
            colorDropdownOpen: false,
            size_ids: [...(line.size_ids || [])],
            sizeQuery: "",
            sizeDropdownOpen: false,
            combination_qtys: combinationQtys,
            notes: line.notes,
            photos: [...line.photos],
        };
        this.state.lines.splice(index, 1);
        this.state.step = "items";
    }

    toggleColor(color) {
        const idx = this.state.item.color_ids.findIndex((c) => c.id === color.id);
        if (idx >= 0) {
            this.state.item.color_ids.splice(idx, 1);
        } else {
            this.state.item.color_ids.push({ id: color.id, name: color.name, html_color: color.html_color || "" });
        }
        this.state.item.colorQuery = "";
        this.syncCombinationRows();
    }

    removeColor(colorId) {
        const idx = this.state.item.color_ids.findIndex((c) => c.id === colorId);
        if (idx >= 0) this.state.item.color_ids.splice(idx, 1);
        this.syncCombinationRows();
    }

    toggleSize(size) {
        const idx = this.state.item.size_ids.findIndex((s) => s.id === size.id);
        if (idx >= 0) {
            this.state.item.size_ids.splice(idx, 1);
        } else {
            this.state.item.size_ids.push({ id: size.id, name: size.name });
        }
        this.state.item.sizeQuery = "";
        this.syncCombinationRows();
    }

    removeSize(sizeId) {
        const idx = this.state.item.size_ids.findIndex((s) => s.id === sizeId);
        if (idx >= 0) this.state.item.size_ids.splice(idx, 1);
        this.syncCombinationRows();
    }

    async createColorValue(name) {
        if (!this.state.colorAttributeId) {
            this.notification.add(_t("No Color attribute configured in products."), { type: "warning" });
            return;
        }
        try {
            const result = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_create_attribute_value",
                [this.state.colorAttributeId, name]
            );
            if (!this.state.colors.find((c) => c.id === result.id)) {
                this.state.colors.push(result);
            }
            this.toggleColor(result);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        }
    }

    async createSizeValue(name) {
        if (!this.state.sizeAttributeId) {
            this.notification.add(_t("No Size attribute configured in products."), { type: "warning" });
            return;
        }
        try {
            const result = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_create_attribute_value",
                [this.state.sizeAttributeId, name]
            );
            if (!this.state.sizes.find((s) => s.id === result.id)) {
                this.state.sizes.push(result);
            }
            this.toggleSize(result);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        }
    }

    removeItem(index) {
        this.state.lines.splice(index, 1);
    }

    async submitEntry() {
        if (!this.canSubmit) {
            this.notification.add(_t("Select a vendor and add at least one item."), { type: "warning" });
            return;
        }
        this.state.saving = true;
        try {
            this.state.submittedEntry = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_create_entry",
                [{
                    vendor_id: this.state.selectedVendor.id,
                    warehouse_id: this.state.warehouse.id,
                    tablet_token: this.state.tabletToken,
                    note: this.state.note,
                    sale_order_id: this._linkedSaleOrderId || false,
                    lines: this.state.lines,
                }]
            );
            this.state.step = "complete";
            this.state.showSummary = false;
            this.notification.add(_t("Manual inward entry submitted."), { type: "success" });
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        } finally {
            this.state.saving = false;
        }
    }

    startNewEntry() {
        this.state.step = "vendor";
        this.state.selectedVendor = null;
        this.state.item = this._emptyItem();
        this.state.lines = [];
        this.state.note = "";
        this.state.tabletToken = this._newTabletToken();
        this.state.submittedEntry = null;
        this.state.showSummary = false;
        this.state.previewPhoto = null;
        this.state.addingToEntry = null;
    }

    switchSection(section) {
        this.state.appSection = section;
        if (section === "entries" && !this.state.entriesList.entries.length) {
            this.loadEntries();
        }
    }

    async loadEntries(page = 1) {
        const limit = 20;
        const offset = (page - 1) * limit;
        this.state.entriesList.loading = true;
        this.state.entriesList.page = page;
        try {
            const result = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_list_entries",
                [this.state.entriesList.query, limit, offset]
            );
            this.state.entriesList.entries = result.entries || [];
            this.state.entriesList.hasMore = result.has_more || false;
        } catch (error) {
            this.notification.add(error.data?.message || error.message || _t("Could not load entries."), { type: "danger" });
        } finally {
            this.state.entriesList.loading = false;
        }
    }

    scheduleEntrySearch() {
        clearTimeout(this._entrySearchTimer);
        this._entrySearchTimer = setTimeout(() => this.loadEntries(1), 300);
    }

    async openViewingEntry(entryId) {
        try {
            this.state.viewingEntry = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_get_entry",
                [entryId]
            );
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        }
    }

    closeViewingEntry() {
        this.state.viewingEntry = null;
        this.state.addingToEntry = null;
        this.state.editingLine = null;
        this.state.lines = [];
        this.state.item = this._emptyItem();
        this.state.editStep = "items";
        this.state.editDoneResult = null;
    }

    get editTotalQty() {
        return this.state.lines.reduce((t, l) => t + Number(l.quantity || 0), 0);
    }

    goToEditReview() {
        if (!this.state.lines.length) {
            this.notification.add(_t("Stage at least one item before reviewing."), { type: "warning" });
            return;
        }
        this.state.editStep = "review";
        this.state.editSummaryExpanded = false;
    }

    goBackToEditItems() {
        this.state.editStep = "items";
    }

    resetEditDone() {
        this.state.editStep = "items";
        this.state.editDoneResult = null;
    }

    doneGoToEntries() {
        this.closeViewingEntry();
        this.switchSection("entries");
    }

    startEditLineCollapsed(line) {
        this.startEditExistingLine(line);
        this.state.editSummaryExpanded = false;
    }

    startAddingToEntry(entry) {
        // entry is the full payload (viewingEntry) which has .lines and .revisions
        this.state.addingToEntry = entry;
        this.state.item = this._emptyItem();
        this.state.lines = [];
        this.state.editingLine = null;
        this.state.editSummaryExpanded = false;
        this.state.editStep = "items";
        this.state.editDoneResult = null;
    }

    startEditExistingLine(line) {
        const combinationQtys = {};
        for (const combo of (line.combination_qtys || [])) {
            const key = combo.color_id && combo.size_id
                ? `c${combo.color_id}_s${combo.size_id}`
                : combo.color_id ? `c${combo.color_id}` : `s${combo.size_id}`;
            combinationQtys[key] = combo.qty || 0;
        }
        this.state.item = {
            description: line.description,
            quantity: line.quantity,
            unit: line.unit || "pcs",
            unit_text: line.unit_text || "",
            sub_qty: line.sub_qty || 1,
            sub_unit: line.sub_unit || "pcs",
            color_ids: [...(line.color_ids || [])],
            colorQuery: "",
            colorDropdownOpen: false,
            size_ids: [...(line.size_ids || [])],
            sizeQuery: "",
            sizeDropdownOpen: false,
            combination_qtys: combinationQtys,
            notes: line.notes || "",
            photos: [],  // existing photos saved on server; can add more
        };
        this.state.editingLine = line;
    }

    cancelEditLine() {
        this.state.item = this._emptyItem();
        this.state.editingLine = null;
    }

    async saveEditedLine() {
        if (!this.state.editingLine || !this.canAddItem) {
            this.notification.add(_t("Enter a valid description and quantity."), { type: "warning" });
            return;
        }
        this.state.saving = true;
        try {
            const updated = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_update_line",
                [this.state.editingLine.id, {
                    description: this.state.item.description.trim(),
                    quantity: Number(this.state.item.quantity || 0),
                    unit: this.state.item.unit || "pcs",
                    unit_text: this.state.item.unit === "other" ? (this.state.item.unit_text || "").trim() : "",
                    sub_qty: this.showSubQty ? Number(this.state.item.sub_qty || 0) : 0,
                    sub_unit: this.showSubQty ? (this.state.item.sub_unit || "").trim() : "",
                    notes: this.state.item.notes.trim(),
                    color_ids: this.state.item.color_ids.map((c) => c.id),
                    size_ids: this.state.item.size_ids.map((s) => s.id),
                    combination_qtys: this.buildCombinationPayload(),
                    new_photos: this.state.item.photos,
                }]
            );
            this.state.viewingEntry = updated;
            this.state.addingToEntry = updated;
            this.state.item = this._emptyItem();
            this.state.editingLine = null;
            this.notification.add(_t("Item updated."), { type: "success" });
            await this.loadEntries(this.state.entriesList.page);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        } finally {
            this.state.saving = false;
        }
    }

    async removeExistingLine(lineId) {
        this.state.saving = true;
        try {
            const updated = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_remove_line",
                [lineId]
            );
            this.state.viewingEntry = updated;
            this.state.addingToEntry = updated;
            if (this.state.editingLine && this.state.editingLine.id === lineId) {
                this.state.item = this._emptyItem();
                this.state.editingLine = null;
            }
            this.notification.add(_t("Item removed."), { type: "success" });
            await this.loadEntries(this.state.entriesList.page);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        } finally {
            this.state.saving = false;
        }
    }

    async submitAdditionalLines() {
        if (!this.state.addingToEntry || !this.state.lines.length) {
            this.notification.add(_t("Add at least one item first."), { type: "warning" });
            return;
        }
        this.state.saving = true;
        try {
            const updated = await this.orm.call(
                "cc.textile.manual.inward",
                "cc_textile_tablet_add_lines_to_entry",
                [this.state.addingToEntry.id, this.state.lines]
            );
            this.state.viewingEntry = updated;
            this.state.addingToEntry = updated;
            this.state.editDoneResult = updated;
            this.state.item = this._emptyItem();
            this.state.lines = [];
            this.state.editingLine = null;
            this.state.editStep = "done";
            this.notification.add(_t("Items added successfully."), { type: "success" });
            await this.loadEntries(this.state.entriesList.page);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, { type: "danger" });
        } finally {
            this.state.saving = false;
        }
    }

    entryStateClass(entry) {
        const map = { draft: "text-bg-secondary", submitted: "text-bg-warning", mapped: "text-bg-info", done: "text-bg-success", cancelled: "text-bg-danger" };
        return map[entry.state] || "text-bg-secondary";
    }
}

registry.category("actions").add(
    "cc_textile_tablet_inventory_transfer.action",
    TabletInventoryTransferAction
);
