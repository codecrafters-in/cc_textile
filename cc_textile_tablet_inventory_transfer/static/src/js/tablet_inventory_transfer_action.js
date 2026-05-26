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
        this.state = useState({
            loading: true,
            saving: false,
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
        return (
            this.state.item.description.trim()
            && Number(this.state.item.quantity || 0) > 0
            && this.state.item.unit_text.trim()
            && this.state.item.photos.length > 0
        );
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
        return this.state.lines.some((line) => !line.unit_text || !line.photos.length);
    }

    get entryStatus() {
        if (!this.state.selectedVendor) {
            return { label: _t("Vendor missing"), className: "text-bg-warning" };
        }
        if (!this.state.lines.length) {
            return { label: _t("No items"), className: "text-bg-warning" };
        }
        if (this.hasIncompleteLines) {
            return { label: _t("Details missing"), className: "text-bg-warning" };
        }
        return { label: _t("Ready to submit"), className: "text-bg-success" };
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
            unit_text: "pcs",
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
        if (!this.canAddItem) {
            this.notification.add(_t("Enter a description, quantity, and at least one photo."), { type: "warning" });
            return;
        }
        this.state.lines.push({
            description: this.state.item.description.trim(),
            quantity: Number(this.state.item.quantity || 0),
            unit_text: this.state.item.unit_text.trim(),
            notes: this.state.item.notes.trim(),
            photos: [...this.state.item.photos],
        });
        this.state.item = this._emptyItem();
    }

    editItem(index) {
        const line = this.state.lines[index];
        this.state.item = {
            description: line.description,
            quantity: line.quantity,
            unit_text: line.unit_text || "",
            notes: line.notes,
            photos: [...line.photos],
        };
        this.state.lines.splice(index, 1);
        this.state.step = "items";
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
    }
}

registry.category("actions").add(
    "cc_textile_tablet_inventory_transfer.action",
    TabletInventoryTransferAction
);
