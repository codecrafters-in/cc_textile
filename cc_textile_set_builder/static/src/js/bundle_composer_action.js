import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

let uidCounter = 1;
const nextId = () => uidCounter++;

export class CcTextileBundleComposer extends Component {
    static template = "cc_textile_set_builder.BundleComposer";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.confirmedDesign = "";
        this.lastHeaderDesign = "";
        this.searchTimers = {};
        this.defaultRoles = ["Kurti", "Bottom", "Dupatta"];

        this.state = useState({
            loading: true,
            saving: false,
            mode: "create", // "create" | "edit"
            bundleId: false,
            draftId: false,
            colourAttribute: false,
            sizeAttribute: false,
            currencySymbol: "",
            customerTypes: [],
            templates: [],
            warehouses: [],
            locations: [],
            locationWarehouseId: false,
            locationPath: [],
            locationSummary: { product_count: 0, total_qty: 0 },
            // Extra locations that each get N complete bundles; the main
            // location keeps the rest. [{key, location_id, bundles}]
            splits: [],
            // Edit mode: where this bundle's stock lies today.
            // [{location_id, name, bundles, pieces}]
            stockByLocation: [],
            purchase: {
                enabled: false,
                vendor_id: false,
                vendor_name: "",
                vendor_results: [],
                vendor_open: false,
                date: new Date().toISOString().slice(0, 10),
                ref: "",
                granularity: "bundle", // what the PO shows: bundle | set | piece
                bundle_qty: "",
                bundle_price: "",
            },
            quick: {
                design: "",
                template_id: false,
                sizes: [],   // [{id, name}] picked for generation
                colours: [], // [{id, name}]
                size_text: "",
                colour_text: "",
            },
            designCheck: null,
            originalDesignNo: "",
            bundle: {
                name: "",
                design_no: "",
                price: 0,
                price_overridden: false,
                ct_prices: {},
                ct_overridden: {},
                category_id: false,
                public_categ_ids: [],
                publish: false,
            },
            sets: [],
        });

        onWillStart(async () => {
            const context = (this.props.action && this.props.action.context) || {};
            const options = {};
            if (context.cc_bc_draft_id) {
                options.draft_id = context.cc_bc_draft_id;
            }
            if (context.cc_bc_bundle_id) {
                options.bundle_id = context.cc_bc_bundle_id;
            }
            if (context.cc_bc_copy_from) {
                options.copy_from_bundle_id = context.cc_bc_copy_from;
            }
            const data = await this.orm.call(
                "cc.textile.bundle.composer", "composer_load", [options]
            );
            this.state.colourAttribute = data.colour_attribute || false;
            this.state.sizeAttribute = data.size_attribute || false;
            this.defaultRoles = data.default_roles && data.default_roles.length
                ? data.default_roles
                : this.defaultRoles;
            this.state.bundle.category_id = data.bundle_category ? data.bundle_category.id : false;
            this.state.bundle.public_categ_ids = data.public_categ_ids || [];
            this.state.currencySymbol = data.currency_symbol || "";
            this.state.customerTypes = data.customer_types || [];
            this.state.templates = data.templates || [];
            this.state.warehouses = data.warehouses || [];
            this.state.locations = data.locations || [];
            this.state.quick.template_id = this.state.templates.length
                ? this.state.templates[0].id : false;
            this.initLocationFromId(data.default_location_id);

            if (data.copy) {
                this.restoreCopyState(data.copy);
            } else if (data.edit) {
                this.restoreEditState(data.edit);
            } else if (data.draft && data.draft.payload) {
                this.state.draftId = data.draft.id;
                this.restoreDraftState(data.draft.payload);
            } else {
                this.addSet();
            }
            this.recomputeTotals();
            this.state.loading = false;
            this.refreshLocationInfo();
            if ((this.state.bundle.design_no || "").trim()) {
                this.checkDesign();
            }
        });
    }

    // ── blank rows ─────────────────────────────────────────────────────
    blankComponent(role, quantity = 1) {
        return {
            key: nextId(),
            variant_id: false,
            role_name: role || "",
            garment_id: false,
            garment_name: "",
            garment_results: [],
            garment_open: false,
            searching: false,
            colour_id: false,
            colour_name: "",
            colour_open: false,
            size_id: false,
            size_name: "",
            size_open: false,
            price: 0,
            price_overridden: false,
            cost_price: 0,
            ct_prices: {},
            ct_overridden: {},
            quantity: quantity,
            on_hand_qty: "",
            on_hand_touched: false,
            qty_at_location: null,
            resolved: null,
        };
    }

    blankSet() {
        const template = this.state.templates[0];
        return {
            key: nextId(),
            mode: "new",
            set_bundle_id: false,
            shared_count: 0,
            template_id: template ? template.id : false,
            collapsed: false,
            dup_open: false,
            dup_colour_name: "",
            dup_size_name: "",
            quantity: 1,
            stock_sets: "",
            default_colour_id: false,
            default_colour_name: "",
            default_colour_open: false,
            default_size_id: false,
            default_size_name: "",
            default_size_open: false,
            po_qty: "",
            po_price: "",
            existing_set: null,
            existing_query: "",
            existing_results: [],
            existing_searching: false,
            name: "",
            price: 0,
            price_overridden: false,
            ct_prices: {},
            ct_overridden: {},
            components: template
                ? template.lines.map((line) =>
                      this.blankComponent(line.role_name, line.default_qty || 1))
                : this.defaultRoles.map((role) => this.blankComponent(role)),
        };
    }

    addSet() {
        this.state.sets.push(this.blankSet());
        this.recomputeTotals();
    }
    applyTemplate(template) {
        const setBlock = this.blankSet();
        setBlock.template_id = template.id;
        setBlock.components = template.lines.map((line) =>
            this.blankComponent(line.role_name, line.default_qty || 1));
        this.state.sets.push(setBlock);
        this.recomputeTotals();
    }
    removeSet(setBlock) {
        const idx = this.state.sets.indexOf(setBlock);
        if (idx >= 0) {
            this.state.sets.splice(idx, 1);
        }
        this.recomputeTotals();
    }
    setMode(setBlock, mode) {
        setBlock.mode = mode;
        this.recomputeTotals();
    }
    toggleCollapse(setBlock) {
        setBlock.collapsed = !setBlock.collapsed;
    }
    addComponent(setBlock) {
        const component = this.blankComponent("");
        this.applyDefaultsToComponent(setBlock, component);
        setBlock.components.push(component);
        this.recomputeTotals();
    }
    removeComponent(setBlock, component) {
        const idx = setBlock.components.indexOf(component);
        if (idx >= 0) {
            setBlock.components.splice(idx, 1);
        }
        this.recomputeTotals();
    }

    // ── set-level defaults (colour / size) ─────────────────────────────
    isDupattaRole(component) {
        return /dupatta/i.test(component.role_name || "");
    }
    applyDefaultsToComponent(setBlock, component) {
        if (setBlock.default_colour_name && !(component.colour_name || "").trim()) {
            component.colour_id = setBlock.default_colour_id;
            component.colour_name = setBlock.default_colour_name;
        }
        // Dupattas are one-size in practice: the size default skips them.
        if (setBlock.default_size_name && !(component.size_name || "").trim()
            && !this.isDupattaRole(component)) {
            component.size_id = setBlock.default_size_id;
            component.size_name = setBlock.default_size_name;
        }
    }
    applySetDefaults(setBlock) {
        for (const component of setBlock.components || []) {
            const before = component.colour_name + "|" + component.size_name;
            this.applyDefaultsToComponent(setBlock, component);
            if (before !== component.colour_name + "|" + component.size_name) {
                component.variant_id = false;
                this.resolveComponent(component);
            }
        }
    }
    onSetDefaultColourInput(setBlock, ev) {
        setBlock.default_colour_name = ev.target.value;
        setBlock.default_colour_id = this.matchValueId(
            this.state.colourAttribute, setBlock.default_colour_name);
        setBlock.default_colour_open = true;
    }
    pickSetDefaultColour(setBlock, value) {
        setBlock.default_colour_id = value.id;
        setBlock.default_colour_name = value.name;
        setBlock.default_colour_open = false;
        this.applySetDefaults(setBlock);
    }
    closeSetDefaultColour(setBlock) {
        setTimeout(() => {
            setBlock.default_colour_open = false;
            this.applySetDefaults(setBlock);
        }, 200);
    }
    onSetDefaultSizeInput(setBlock, ev) {
        setBlock.default_size_name = ev.target.value;
        setBlock.default_size_id = this.matchValueId(
            this.state.sizeAttribute, setBlock.default_size_name);
        setBlock.default_size_open = true;
    }
    pickSetDefaultSize(setBlock, value) {
        setBlock.default_size_id = value.id;
        setBlock.default_size_name = value.name;
        setBlock.default_size_open = false;
        this.applySetDefaults(setBlock);
    }
    closeSetDefaultSize(setBlock) {
        setTimeout(() => {
            setBlock.default_size_open = false;
            this.applySetDefaults(setBlock);
        }, 200);
    }

    // "Sets in Stock" helper: typing N prefills every row's on-hand with
    // N x qty-per-set. Rows stay editable afterwards (e.g. extra dupattas).
    onSetStockSetsInput(setBlock, ev) {
        setBlock.stock_sets = ev.target.value;
        const setsCount = this.num(ev.target.value);
        if (setsCount <= 0) {
            return;
        }
        for (const component of setBlock.components || []) {
            const perSet = this.num(component.quantity) || 1;
            component.on_hand_qty = String(setsCount * perSet);
            component.on_hand_touched = true;
        }
    }

    // ── quick generate: design no + template + sizes x colours -> sets ──
    quickIsSelected(kind, value) {
        const list = kind === "size" ? this.state.quick.sizes : this.state.quick.colours;
        return list.some((entry) => entry.name.toLowerCase() === value.name.toLowerCase());
    }
    toggleQuickValue(kind, value) {
        const list = kind === "size" ? this.state.quick.sizes : this.state.quick.colours;
        const index = list.findIndex(
            (entry) => entry.name.toLowerCase() === value.name.toLowerCase());
        if (index >= 0) {
            list.splice(index, 1);
        } else {
            list.push({ id: value.id || false, name: value.name });
        }
    }
    addQuickText(kind) {
        const quick = this.state.quick;
        const field = kind === "size" ? "size_text" : "colour_text";
        const name = (quick[field] || "").trim();
        if (!name) {
            return;
        }
        const attribute = kind === "size" ? this.state.sizeAttribute : this.state.colourAttribute;
        this.toggleQuickValue(kind, { id: this.matchValueId(attribute, name), name });
        quick[field] = "";
    }
    onQuickTextKeydown(kind, ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.addQuickText(kind);
        }
    }
    onQuickTemplateSelect(ev) {
        this.state.quick.template_id = parseInt(ev.target.value) || false;
    }
    quickCustomValues(kind) {
        // Picked values that are not (or no longer) in the attribute list.
        const attribute = kind === "size" ? this.state.sizeAttribute : this.state.colourAttribute;
        const known = new Set(
            (attribute ? attribute.values : []).map((value) => value.name.toLowerCase()));
        const list = kind === "size" ? this.state.quick.sizes : this.state.quick.colours;
        return list.filter((entry) => !known.has(entry.name.toLowerCase()));
    }

    generateSets() {
        const quick = this.state.quick;
        const design = (quick.design || "").trim();
        if (!design) {
            this.notification.add(_t("Enter the design number first."), { type: "warning" });
            return;
        }
        const template = this.state.templates.find((t) => t.id === quick.template_id)
            || this.state.templates[0];
        const roleLines = template
            ? template.lines
            : this.defaultRoles.map((role) => ({ role_name: role, default_qty: 1 }));
        if (!quick.sizes.length) {
            this.notification.add(_t("Pick at least one size first."), { type: "warning" });
            return;
        }
        const colours = quick.colours.length ? quick.colours : [null];
        const sizes = quick.sizes;

        // Drop the initial untouched empty set so generation starts clean.
        if (this.state.sets.length === 1) {
            const only = this.state.sets[0];
            const untouched = only.mode === "new" && !(only.name || "").trim() &&
                (only.components || []).every(
                    (component) => !(component.garment_name || "").trim());
            if (untouched) {
                this.state.sets = [];
            }
        }

        if (!(this.state.bundle.design_no || "").trim()) {
            this.state.bundle.design_no = design;
            this.lastHeaderDesign = design;
        }
        const created = [];
        for (const colour of colours) {
            for (const size of sizes) {
                const setBlock = this.blankSet();
                setBlock.template_id = template ? template.id : false;
                setBlock.name = ["Set", design, size ? size.name : "", colour ? colour.name : ""]
                    .filter(Boolean).join(" ");
                if (colour) {
                    setBlock.default_colour_id = colour.id;
                    setBlock.default_colour_name = colour.name;
                }
                if (size) {
                    setBlock.default_size_id = size.id;
                    setBlock.default_size_name = size.name;
                }
                setBlock.components = roleLines.map((line) => {
                    const component = this.blankComponent(
                        line.role_name, line.default_qty || 1);
                    component.garment_name = line.role_name + " " + design;
                    if (colour) {
                        component.colour_id = colour.id;
                        component.colour_name = colour.name;
                    }
                    // Dupattas are one-size: the generated size skips them.
                    if (size && !this.isDupattaRole(component)) {
                        component.size_id = size.id;
                        component.size_name = size.name;
                    }
                    return component;
                });
                this.state.sets.push(setBlock);
                created.push(setBlock);
            }
        }

        if (!(this.state.bundle.name || "").trim()) {
            this.state.bundle.name = "Design " + design;
        }

        this.recomputeTotals();
        for (const setBlock of created) {
            for (const component of setBlock.components) {
                this.resolveComponent(component);
            }
        }
        this.notification.add(
            _t("%s set(s) generated. Fill costs and stock, then copy prices across sets.",
                created.length),
            { type: "success" }
        );
    }

    // Copy one set's prices (piece cost/sale, customer-type cells, set price)
    // to every other set, matched by role.
    copyPricesToAllSets(source) {
        const sourceByRole = {};
        for (const component of source.components || []) {
            const key = (component.role_name || "").trim().toLowerCase();
            (sourceByRole[key] = sourceByRole[key] || []).push(component);
        }
        let touched = 0;
        for (const target of this.state.sets) {
            if (target === source || target.mode === "existing") {
                continue;
            }
            const counters = {};
            for (const component of target.components || []) {
                const key = (component.role_name || "").trim().toLowerCase();
                const list = sourceByRole[key] || [];
                if (!list.length) {
                    continue;
                }
                const index = counters[key] || 0;
                counters[key] = index + 1;
                const sourceComponent = list[Math.min(index, list.length - 1)];
                component.cost_price = sourceComponent.cost_price;
                component.price = sourceComponent.price;
                component.price_overridden = sourceComponent.price_overridden;
                component.ct_prices = { ...sourceComponent.ct_prices };
                component.ct_overridden = { ...sourceComponent.ct_overridden };
            }
            if (source.price_overridden) {
                target.price = source.price;
                target.price_overridden = true;
            }
            target.ct_prices = { ...source.ct_prices };
            target.ct_overridden = { ...source.ct_overridden };
            touched++;
        }
        this.recomputeTotals();
        this.notification.add(
            _t("Prices copied to %s other set(s).", touched), { type: "success" }
        );
    }

    setUsesColour(setBlock) {
        return (setBlock.components || []).some(
            (component) => (component.colour_name || "").trim());
    }
    setUsesSize(setBlock) {
        return (setBlock.components || []).some(
            (component) => (component.size_name || "").trim());
    }
    warnDupattaSize(component) {
        if (this.isDupattaRole(component) && (component.size_name || "").trim()
            && !component.size_warned) {
            component.size_warned = true;
            this.notification.add(
                _t("Heads up: dupattas usually have no size — remove it unless this one really does."),
                { type: "warning" }
            );
        }
    }

    // ── duplicate set (plain or with another colour) ───────────────────
    cloneSet(setBlock) {
        const clone = JSON.parse(JSON.stringify(setBlock));
        clone.key = nextId();
        clone.mode = setBlock.mode === "existing" ? "existing" : "new";
        clone.set_bundle_id = false;
        clone.shared_count = 0;
        clone.collapsed = false;
        clone.dup_open = false;
        clone.dup_colour_name = "";
        clone.dup_size_name = "";
        clone.components = (clone.components || []).map((component) => ({
            ...component,
            key: nextId(),
            variant_id: false,
            garment_results: [],
            garment_open: false,
            colour_open: false,
            size_open: false,
            searching: false,
            on_hand_touched: !!(component.on_hand_qty || component.on_hand_qty === 0),
            resolved: null,
        }));
        return clone;
    }
    duplicateSet(setBlock) {
        const clone = this.cloneSet(setBlock);
        if (clone.name) {
            clone.name = clone.name + " " + _t("(copy)");
        }
        this.state.sets.push(clone);
        this.recomputeTotals();
        for (const component of clone.components) {
            this.resolveComponent(component);
        }
    }
    duplicateSetWithColour(setBlock, colourName) {
        this.duplicateSetSwapped(setBlock, "colour", colourName);
    }
    duplicateSetWithSize(setBlock, sizeName) {
        this.duplicateSetSwapped(setBlock, "size", sizeName);
    }
    // Duplicate a set swapping one axis (colour or size) on every row, renaming
    // the copy by replacing the old axis token in the set name when present.
    duplicateSetSwapped(setBlock, axis, valueName) {
        const name = (valueName || "").trim();
        if (!name) {
            return;
        }
        const attribute = axis === "colour" ? this.state.colourAttribute : this.state.sizeAttribute;
        const idField = axis === "colour" ? "colour_id" : "size_id";
        const nameField = axis === "colour" ? "colour_name" : "size_name";
        const clone = this.cloneSet(setBlock);
        const valueId = this.matchValueId(attribute, name);
        const oldValues = [...new Set(
            (setBlock.components || [])
                .map((component) => (component[nameField] || "").trim())
                .filter(Boolean)
        )];
        for (const component of clone.components) {
            component[idField] = valueId;
            component[nameField] = name;
        }
        // Rename: swap the old colour/size token when the set name carries it.
        let newName = clone.name || "";
        let swapped = false;
        for (const oldValue of oldValues) {
            const pattern = new RegExp(oldValue.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i");
            if (pattern.test(newName)) {
                newName = newName.replace(pattern, name);
                swapped = true;
                break;
            }
        }
        if (!swapped && newName) {
            newName = newName + " — " + name;
        }
        clone.name = newName;
        setBlock.dup_open = false;
        setBlock.dup_colour_name = "";
        setBlock.dup_size_name = "";
        this.state.sets.push(clone);
        this.recomputeTotals();
        for (const component of clone.components) {
            this.resolveComponent(component);
        }
    }
    toggleDupMenu(setBlock) {
        setBlock.dup_open = !setBlock.dup_open;
    }

    // ── save current set as a reusable template ────────────────────────
    async saveSetAsTemplate(setBlock) {
        const roles = (setBlock.components || [])
            .filter((component) => (component.role_name || "").trim())
            .map((component) => ({
                role_name: component.role_name.trim(),
                default_qty: this.num(component.quantity) || 1,
            }));
        if (!roles.length) {
            this.notification.add(
                _t("Give each garment row a role first (e.g. Kurti)."), { type: "warning" }
            );
            return;
        }
        const name = window.prompt(_t("Template name"), setBlock.name || "");
        if (!name || !name.trim()) {
            return;
        }
        try {
            const template = await this.orm.call(
                "cc.textile.bundle.composer", "composer_save_template", [name.trim(), roles]
            );
            this.state.templates.push(template);
            this.notification.add(_t("Template saved."), { type: "success" });
        } catch (error) {
            throw error;
        }
    }

    debounce(key, fn, delay = 220) {
        clearTimeout(this.searchTimers[key]);
        this.searchTimers[key] = setTimeout(fn, delay);
    }

    // ── stock location cascade ─────────────────────────────────────────
    get locationById() {
        const map = {};
        for (const location of this.state.locations) {
            map[location.id] = location;
        }
        return map;
    }
    locationOptions(parentId) {
        return this.state.locations.filter((location) => location.parent_id === parentId);
    }
    get locationLevels() {
        const levels = [];
        const warehouse = this.state.warehouses.find(
            (w) => w.id === this.state.locationWarehouseId
        );
        if (!warehouse) {
            return levels;
        }
        // From the warehouse itself, so a godown next to WH/Stock is offered too.
        let parent = warehouse.view_location_id || warehouse.lot_stock_id;
        for (let index = 0; index < 6; index++) {
            const options = this.locationOptions(parent);
            if (!options.length) {
                break;
            }
            const selected = this.state.locationPath[index] || false;
            levels.push({ index, options, selected });
            if (!selected) {
                break;
            }
            parent = selected;
        }
        return levels;
    }
    get currentLocationId() {
        if (this.state.locationPath.length) {
            return this.state.locationPath[this.state.locationPath.length - 1];
        }
        const warehouse = this.state.warehouses.find(
            (w) => w.id === this.state.locationWarehouseId
        );
        return warehouse ? warehouse.lot_stock_id : false;
    }
    get currentLocationName() {
        const locationId = this.currentLocationId;
        const location = this.locationById[locationId];
        if (location) {
            return location.complete_name || location.name;
        }
        const warehouse = this.state.warehouses.find(
            (w) => w.id === this.state.locationWarehouseId
        );
        return warehouse ? warehouse.name : "";
    }
    initLocationFromId(locationId) {
        const byId = this.locationById;
        const chain = [];
        let current = byId[locationId];
        while (current) {
            chain.unshift(current);
            const parentId = current.parent_id;
            const warehouse = this.state.warehouses.find(
                (w) => (w.view_location_id || w.lot_stock_id) === parentId
            );
            if (warehouse) {
                this.state.locationWarehouseId = warehouse.id;
                this.state.locationPath = chain.map((location) => location.id);
                return;
            }
            current = byId[parentId];
        }
        if (this.state.warehouses.length) {
            this.state.locationWarehouseId = this.state.warehouses[0].id;
            this.state.locationPath = [];
        }
    }
    onWarehouseSelect(ev) {
        this.state.locationWarehouseId = parseInt(ev.target.value) || false;
        this.state.locationPath = [];
        this.refreshLocationInfo();
    }
    onLocationLevelSelect(index, ev) {
        const value = parseInt(ev.target.value) || false;
        const path = this.state.locationPath.slice(0, index);
        if (value) {
            path.push(value);
        }
        this.state.locationPath = path;
        this.refreshLocationInfo();
    }
    async refreshLocationInfo() {
        const locationId = this.currentLocationId;
        if (!locationId) {
            this.state.locationSummary = { product_count: 0, total_qty: 0 };
            return;
        }
        this.state.locationSummary = await this.orm.call(
            "cc.textile.bundle.composer", "composer_location_summary", [locationId]
        );
        const components = [];
        for (const setBlock of this.state.sets) {
            for (const component of setBlock.components || []) {
                if (component.variant_id) {
                    components.push(component);
                }
            }
        }
        if (!components.length) {
            return;
        }
        const stock = await this.orm.call(
            "cc.textile.bundle.composer", "composer_stock_at_location",
            [components.map((component) => component.variant_id), locationId]
        );
        for (const component of components) {
            const entry = stock[component.variant_id];
            component.qty_at_location = entry ? entry.qty : 0;
        }
        if (this.state.mode === "edit") {
            // Another location: its stock replaces what was typed for the old one.
            if (this.editStockLocationId && this.editStockLocationId !== locationId) {
                for (const component of components) {
                    component.on_hand_touched = false;
                }
            }
            this.editStockLocationId = locationId;
            this.applyEditOnHandShares();
        }
    }

    /**
     * Edit mode: the On-hand column shows the stock at the chosen location.
     * A garment used in several sets (e.g. a dupatta) is split over its rows
     * so they add up to the real stock. Rows of a garment the user already
     * typed into are left alone.
     */
    applyEditOnHandShares() {
        const rowsByVariant = {};
        for (const setBlock of this.state.sets) {
            if (setBlock.mode !== "edit") {
                continue;
            }
            for (const component of setBlock.components || []) {
                if (component.variant_id) {
                    (rowsByVariant[component.variant_id] ||= []).push(component);
                }
            }
        }
        for (const rows of Object.values(rowsByVariant)) {
            if (rows.some((row) => row.on_hand_touched)) {
                continue;
            }
            const total = this.num(rows[0].qty_at_location);
            const weights = rows.map((row) => Math.max(this.num(row.quantity), 0) || 1);
            const weightSum = weights.reduce((a, b) => a + b, 0);
            const whole = Number.isInteger(total);
            const shares = weights.map((weight) => {
                const share = (total * weight) / weightSum;
                return whole ? Math.floor(share) : this.round2(share);
            });
            shares[0] = this.round2(shares[0] + total - shares.reduce((a, b) => a + b, 0));
            rows.forEach((row, index) => {
                row.on_hand_qty = shares[index];
            });
        }
    }

    /** Edit mode: switch the stock location to one row of the stock table. */
    useStockLocation(locationId) {
        this.initLocationFromId(locationId);
        this.refreshLocationInfo();
    }

    // ── split over several locations ───────────────────────────────────
    get splitLocationOptions() {
        return this.state.locations;
    }
    addSplit() {
        this.state.splits.push({ key: nextId(), location_id: false, bundles: "" });
    }
    removeSplit(split) {
        this.state.splits = this.state.splits.filter((row) => row.key !== split.key);
    }
    onSplitLocation(split, ev) {
        split.location_id = parseInt(ev.target.value) || false;
    }
    /** Complete bundles the build will put into stock. */
    get splitAvailableBundles() {
        const purchase = this.state.purchase;
        if (purchase.enabled && purchase.granularity === "bundle") {
            return this.purchaseBundleQty;
        }
        const producible = this.bundleProducibleSets;
        return producible === null ? 0 : producible;
    }
    get splitBundlesTotal() {
        return this.state.splits.reduce((total, split) => total + this.num(split.bundles), 0);
    }
    get splitMainBundles() {
        return this.splitAvailableBundles - this.splitBundlesTotal;
    }
    /** More bundles split than the stock makes (only once stock is entered). */
    get splitOver() {
        return this.splitAvailableBundles > 0 && this.splitMainBundles < 0;
    }
    get splitsValid() {
        const used = new Set([this.currentLocationId]);
        for (const split of this.state.splits) {
            const bundles = this.num(split.bundles);
            if (!split.location_id || used.has(split.location_id)) {
                return false;
            }
            if (bundles <= 0 || !Number.isInteger(bundles)) {
                return false;
            }
            used.add(split.location_id);
        }
        return this.splitMainBundles >= 0;
    }
    get splitSummary() {
        return this.state.splits
            .filter((split) => split.location_id && this.num(split.bundles) > 0)
            .map((split) => {
                const location = this.locationById[split.location_id];
                return {
                    key: split.key,
                    name: location ? location.complete_name || location.name : "",
                    bundles: this.num(split.bundles),
                };
            });
    }

    // ── existing set picker ────────────────────────────────────────────
    onExistingQuery(setBlock, ev) {
        setBlock.existing_query = ev.target.value;
        setBlock.existing_set = null;
        const query = setBlock.existing_query;
        this.debounce("set-" + setBlock.key, async () => {
            setBlock.existing_searching = true;
            setBlock.existing_results = await this.orm.call(
                "cc.textile.bundle.composer", "composer_search_sets", [query]
            );
            setBlock.existing_searching = false;
        });
    }
    pickExistingSet(setBlock, result) {
        setBlock.existing_set = result;
        setBlock.existing_query = result.name;
        setBlock.existing_results = [];
        this.recomputeTotals();
    }
    clearExistingSet(setBlock) {
        setBlock.existing_set = null;
        setBlock.existing_query = "";
        setBlock.existing_results = [];
        this.recomputeTotals();
    }

    // ── garment picker (existing OR create-by-name) ────────────────────
    onGarmentInput(component, ev) {
        component.garment_name = ev.target.value;
        component.garment_id = false;
        component.variant_id = false;
        component.garment_open = true;
        const query = component.garment_name;
        this.debounce("garment-" + component.key, async () => {
            component.searching = true;
            const results = await this.orm.call(
                "cc.textile.bundle.composer", "composer_search_garments", [query]
            );
            component.garment_results = results;
            component.searching = false;
            // Auto-link when the typed name exactly matches an existing garment.
            const exact = results.find(
                (g) => g.name.toLowerCase() === (query || "").trim().toLowerCase()
            );
            if (exact) {
                component.garment_id = exact.id;
            }
            this.resolveComponent(component);
        });
    }
    pickGarment(component, garment) {
        component.garment_id = garment.id;
        component.garment_name = garment.name;
        component.garment_results = [];
        component.garment_open = false;
        component.variant_id = false;
        if (!component.price) {
            component.price = garment.list_price || 0;
        }
        if (!this.num(component.cost_price)) {
            component.cost_price = garment.standard_price || 0;
        }
        this.recomputeTotals();
        this.resolveComponent(component);
    }
    closeGarment(component) {
        setTimeout(() => (component.garment_open = false), 200);
    }

    // ── colour / size pickers (existing values OR create-by-name) ──────
    valuesFor(attribute, typed) {
        if (!attribute) {
            return [];
        }
        const text = (typed || "").trim().toLowerCase();
        if (!text) {
            return attribute.values;
        }
        return attribute.values.filter((v) => v.name.toLowerCase().includes(text));
    }
    matchValueId(attribute, name) {
        if (!attribute) {
            return false;
        }
        const text = (name || "").trim().toLowerCase();
        const match = attribute.values.find((v) => v.name.toLowerCase() === text);
        return match ? match.id : false;
    }

    onColourInput(component, ev) {
        component.colour_name = ev.target.value;
        component.colour_id = this.matchValueId(this.state.colourAttribute, component.colour_name);
        component.colour_open = true;
        component.variant_id = false;
        this.resolveComponent(component);
    }
    pickColour(component, value) {
        component.colour_id = value.id;
        component.colour_name = value.name;
        component.colour_open = false;
        component.variant_id = false;
        this.resolveComponent(component);
    }
    closeColour(component) {
        setTimeout(() => (component.colour_open = false), 200);
    }

    onSizeInput(component, ev) {
        component.size_name = ev.target.value;
        component.size_id = this.matchValueId(this.state.sizeAttribute, component.size_name);
        component.size_open = true;
        component.variant_id = false;
        this.warnDupattaSize(component);
        this.resolveComponent(component);
    }
    pickSize(component, value) {
        component.size_id = value.id;
        component.size_name = value.name;
        component.size_open = false;
        component.variant_id = false;
        this.warnDupattaSize(component);
        this.resolveComponent(component);
    }
    closeSize(component) {
        setTimeout(() => (component.size_open = false), 200);
    }

    resolveComponent(component) {
        if (!(component.garment_name || "").trim()) {
            component.resolved = null;
            component.variant_id = false;
            return;
        }
        this.debounce("resolve-" + component.key, async () => {
            component.resolved = await this.orm.call(
                "cc.textile.bundle.composer",
                "composer_resolve_variant",
                [
                    component.garment_id || false,
                    component.garment_name || false,
                    component.colour_id || false,
                    component.colour_name || false,
                    component.size_id || false,
                    component.size_name || false,
                    this.currentLocationId || false,
                ]
            );
            const resolved = component.resolved;
            if (resolved && resolved.status === "exists") {
                component.variant_id = resolved.variant_id;
                component.qty_at_location = resolved.qty_at_location;
                if (!this.num(component.cost_price) && resolved.cost_price) {
                    component.cost_price = resolved.cost_price;
                }
            } else {
                component.variant_id = false;
                component.qty_at_location = null;
            }
        }, 250);
    }

    // ── pricing roll-up (base + per customer type) ─────────────────────
    round2(value) {
        return Math.round((parseFloat(value) || 0) * 100) / 100;
    }
    num(value) {
        return parseFloat(value) || 0;
    }

    // Base price a piece contributes to its set for a given customer type.
    // Default = the piece's base price unless that customer-type cell is overridden.
    componentCtPrice(component, ctId) {
        if (component.ct_overridden[ctId]) {
            return this.num(component.ct_prices[ctId]);
        }
        return this.num(component.price);
    }

    // Auto set total = Σ (piece price × piece qty); existing sets use their own price.
    setBaseTotal(setBlock) {
        if (setBlock.mode === "existing") {
            return setBlock.existing_set ? this.num(setBlock.existing_set.price) : 0;
        }
        return setBlock.components.reduce(
            (sum, c) => sum + this.num(c.price) * this.num(c.quantity),
            0
        );
    }
    setCtBaseTotal(setBlock, ctId) {
        if (setBlock.mode === "existing") {
            if (!setBlock.existing_set) {
                return 0;
            }
            const ctPrices = setBlock.existing_set.ct_prices || {};
            const value = ctPrices[ctId];
            return value === undefined || value === null
                ? this.num(setBlock.existing_set.price)
                : this.num(value);
        }
        return setBlock.components.reduce(
            (sum, c) => sum + this.componentCtPrice(c, ctId) * this.num(c.quantity),
            0
        );
    }

    // Auto bundle total = Σ (effective set price × set qty).
    bundleBaseTotal() {
        return this.state.sets.reduce(
            (sum, s) => sum + this.num(s.price) * this.num(s.quantity),
            0
        );
    }
    bundleCtBaseTotal(ctId) {
        return this.state.sets.reduce(
            (sum, s) => sum + this.num(s.ct_prices[ctId]) * this.num(s.quantity),
            0
        );
    }

    // A base price left on auto and not derivable from pieces falls back to
    // the highest customer-type price: the base becomes list_price, which the
    // shop price filter and every pricelist fallback read, and the max is the
    // one value that never undercuts a price the user actually typed.
    componentCtFallback(component) {
        let best = 0;
        for (const ct of this.state.customerTypes) {
            // Overridden cells only: the rest are about to be defaulted from
            // the very price being derived here.
            if (component.ct_overridden[ct.id]) {
                best = Math.max(best, this.num(component.ct_prices[ct.id]));
            }
        }
        return this.round2(best);
    }
    setCtFallback(setBlock) {
        let best = 0;
        for (const ct of this.state.customerTypes) {
            const value = setBlock.ct_overridden[ct.id]
                ? this.num(setBlock.ct_prices[ct.id])
                : this.setCtBaseTotal(setBlock, ct.id);
            best = Math.max(best, value);
        }
        return this.round2(best);
    }
    bundleCtFallback() {
        let best = 0;
        for (const ct of this.state.customerTypes) {
            const value = this.state.bundle.ct_overridden[ct.id]
                ? this.num(this.state.bundle.ct_prices[ct.id])
                : this.bundleCtBaseTotal(ct.id);
            best = Math.max(best, value);
        }
        return this.round2(best);
    }

    // ── cost / profit / stock figures ──────────────────────────────────
    setCostTotal(setBlock) {
        if (setBlock.mode === "existing") {
            return 0;
        }
        return setBlock.components.reduce(
            (sum, c) => sum + this.num(c.cost_price) * this.num(c.quantity),
            0
        );
    }
    get bundleCostPerSet() {
        return this.round2(this.state.sets.reduce(
            (sum, s) => sum + this.setCostTotal(s) * this.num(s.quantity),
            0
        ));
    }
    get bundleSalesPerSet() {
        return this.round2(this.state.bundle.price);
    }
    get profitPerSet() {
        return this.round2(this.bundleSalesPerSet - this.bundleCostPerSet);
    }
    get profitPct() {
        if (!this.bundleCostPerSet) {
            return 0;
        }
        return Math.round((this.profitPerSet / this.bundleCostPerSet) * 10000) / 100;
    }
    get piecesPerBundle() {
        return this.state.sets.reduce((sum, setBlock) => {
            if (setBlock.mode === "existing") {
                const parts = setBlock.existing_set
                    ? setBlock.existing_set.components.reduce(
                          (s, c) => s + this.num(c.quantity), 0)
                    : 0;
                return sum + parts * this.num(setBlock.quantity);
            }
            const parts = setBlock.components.reduce(
                (s, c) => s + this.num(c.quantity), 0);
            return sum + parts * this.num(setBlock.quantity);
        }, 0);
    }
    get stockPieces() {
        let total = 0;
        for (const setBlock of this.state.sets) {
            for (const component of setBlock.components || []) {
                if (component.on_hand_qty !== "" && component.on_hand_qty !== null) {
                    total += this.num(component.on_hand_qty);
                }
            }
        }
        return total;
    }
    producibleSets(setBlock) {
        if (setBlock.mode === "existing" || !(setBlock.components || []).length) {
            return null;
        }
        let minimum = null;
        for (const component of setBlock.components) {
            if (component.on_hand_qty === "" || component.on_hand_qty === null) {
                continue;
            }
            const quantity = this.num(component.quantity) || 1;
            const producible = Math.floor(this.num(component.on_hand_qty) / quantity);
            minimum = minimum === null ? producible : Math.min(minimum, producible);
        }
        return minimum;
    }
    get bundleProducibleSets() {
        let minimum = null;
        for (const setBlock of this.state.sets) {
            const producible = this.producibleSets(setBlock);
            if (producible === null) {
                continue;
            }
            const perBundle = this.num(setBlock.quantity) || 1;
            const bundles = Math.floor(producible / perBundle);
            minimum = minimum === null ? bundles : Math.min(minimum, bundles);
        }
        return minimum;
    }

    // Re-flow every total that the user has NOT manually overridden. Overridden
    // fields keep their value (with a "reset to auto" affordance in the UI).
    recomputeTotals() {
        const cts = this.state.customerTypes;
        for (const setBlock of this.state.sets) {
            if (setBlock.mode !== "existing") {
                for (const component of setBlock.components) {
                    if (!component.price_overridden) {
                        const fallback = this.componentCtFallback(component);
                        if (fallback > 0) {
                            component.price = fallback;
                        }
                    }
                    for (const ct of cts) {
                        if (!component.ct_overridden[ct.id]) {
                            component.ct_prices[ct.id] = this.round2(component.price);
                        }
                    }
                }
            }
            if (!setBlock.price_overridden) {
                const auto = this.round2(this.setBaseTotal(setBlock));
                setBlock.price = auto > 0 ? auto : this.setCtFallback(setBlock);
            }
            for (const ct of cts) {
                if (!setBlock.ct_overridden[ct.id]) {
                    setBlock.ct_prices[ct.id] = this.round2(this.setCtBaseTotal(setBlock, ct.id));
                }
            }
        }
        if (!this.state.bundle.price_overridden) {
            const auto = this.round2(this.bundleBaseTotal());
            this.state.bundle.price = auto > 0 ? auto : this.bundleCtFallback();
        }
        for (const ct of cts) {
            if (!this.state.bundle.ct_overridden[ct.id]) {
                this.state.bundle.ct_prices[ct.id] = this.round2(this.bundleCtBaseTotal(ct.id));
            }
        }
    }

    // ── price / quantity input handlers ────────────────────────────────
    onComponentPriceInput(component, ev) {
        component.price = this.num(ev.target.value);
        component.price_overridden = true;
        this.recomputeTotals();
    }
    resetComponentPrice(component) {
        component.price_overridden = false;
        component.price = 0;
        this.recomputeTotals();
    }
    onComponentCostInput(component, ev) {
        component.cost_price = this.num(ev.target.value);
    }
    onComponentQtyInput(component, ev) {
        component.quantity = this.num(ev.target.value);
        this.recomputeTotals();
    }
    onComponentOnHandInput(component, ev) {
        component.on_hand_qty = ev.target.value;
        component.on_hand_touched = true;
    }
    onComponentCtInput(component, ct, ev) {
        component.ct_prices[ct.id] = this.num(ev.target.value);
        component.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetComponentCt(component, ct) {
        component.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    onSetQtyInput(setBlock, ev) {
        setBlock.quantity = this.num(ev.target.value);
        this.recomputeTotals();
    }
    onSetPriceInput(setBlock, ev) {
        setBlock.price = this.num(ev.target.value);
        setBlock.price_overridden = true;
        this.recomputeTotals();
    }
    resetSetPrice(setBlock) {
        setBlock.price_overridden = false;
        this.recomputeTotals();
    }
    onSetCtInput(setBlock, ct, ev) {
        setBlock.ct_prices[ct.id] = this.num(ev.target.value);
        setBlock.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetSetCt(setBlock, ct) {
        setBlock.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    onBundlePriceInput(ev) {
        this.state.bundle.price = this.num(ev.target.value);
        this.state.bundle.price_overridden = true;
        this.recomputeTotals();
    }
    resetBundlePrice() {
        this.state.bundle.price_overridden = false;
        this.recomputeTotals();
    }
    onBundleCtInput(ct, ev) {
        this.state.bundle.ct_prices[ct.id] = this.num(ev.target.value);
        this.state.bundle.ct_overridden[ct.id] = true;
        this.recomputeTotals();
    }
    resetBundleCt(ct) {
        this.state.bundle.ct_overridden[ct.id] = false;
        this.recomputeTotals();
    }

    // ── purchase card ──────────────────────────────────────────────────
    togglePurchase() {
        this.state.purchase.enabled = !this.state.purchase.enabled;
    }
    onVendorInput(ev) {
        const purchase = this.state.purchase;
        purchase.vendor_name = ev.target.value;
        purchase.vendor_id = false;
        purchase.vendor_open = true;
        const query = purchase.vendor_name;
        this.debounce("vendor", async () => {
            purchase.vendor_results = await this.orm.call(
                "cc.textile.bundle.composer", "composer_search_vendors", [query]
            );
        });
    }
    pickVendor(vendor) {
        const purchase = this.state.purchase;
        purchase.vendor_id = vendor.id;
        purchase.vendor_name = vendor.name;
        purchase.vendor_results = [];
        purchase.vendor_open = false;
    }
    closeVendor() {
        setTimeout(() => (this.state.purchase.vendor_open = false), 200);
    }
    // Editing the per-bundle purchase cost spreads it over the per-piece costs
    // (they stay authoritative — they price the PO lines). Greedy rounding: the
    // last row absorbs the cent residual so the total matches what was typed
    // (100 over 9 pieces => 8 x 11.11 + 1 x 11.12, not 9 x 11.11 = 99.99).
    onPurchaseCostPerSetChange(ev) {
        const target = this.num(ev.target.value);
        const current = this.bundleCostPerSet;
        const rows = [];
        for (const setBlock of this.state.sets) {
            if (setBlock.mode === "existing") {
                continue;
            }
            for (const component of setBlock.components) {
                const weight = (this.num(component.quantity) || 1) *
                    (this.num(setBlock.quantity) || 1);
                rows.push({ component, weight });
            }
        }
        if (!rows.length || target < 0) {
            return;
        }
        const totalWeight = rows.reduce((sum, row) => sum + row.weight, 0) || 1;
        const factor = current > 0 ? target / current : 0;
        let remaining = target;
        rows.forEach((row, index) => {
            let cost;
            if (index === rows.length - 1) {
                cost = this.round2(remaining / row.weight);
            } else if (current > 0) {
                cost = this.round2(this.num(row.component.cost_price) * factor);
            } else {
                cost = this.round2(target / totalWeight);
            }
            cost = Math.max(cost, 0);
            row.component.cost_price = cost;
            remaining = this.round2(remaining - cost * row.weight);
        });
    }

    ctPayload(dict) {
        const out = {};
        for (const ct of this.state.customerTypes) {
            out[ct.id] = this.round2(dict[ct.id]);
        }
        return out;
    }

    // ── validation ─────────────────────────────────────────────────────
    setStatus(setBlock) {
        if (setBlock.mode === "existing") {
            return setBlock.existing_set ? "ok" : "missing";
        }
        if (!(setBlock.name || "").trim() || !setBlock.components.length) {
            return "missing";
        }
        for (const component of setBlock.components) {
            if (!(component.garment_name || "").trim()) {
                return "missing";
            }
        }
        return "ok";
    }

    get validationChecklist() {
        const items = [
            { label: _t("Bundle name"), ok: !!(this.state.bundle.name || "").trim() },
            { label: _t("At least one set"), ok: this.state.sets.length > 0 },
            {
                label: _t("Every set complete"),
                ok: this.state.sets.length > 0 &&
                    this.state.sets.every((setBlock) => this.setStatus(setBlock) === "ok"),
            },
            { label: _t("Stock location chosen"), ok: !!this.currentLocationId },
        ];
        const missingPrices = this.missingPrices;
        items.push({
            label: missingPrices.length
                ? _t("Price missing: %s", this.shortList(missingPrices))
                : _t("Prices filled"),
            ok: !missingPrices.length,
        });
        const missingSizes = this.missingSizes;
        items.push({
            label: missingSizes.length
                ? _t("Size missing: %s", this.shortList(missingSizes))
                : _t("Sizes filled"),
            ok: !missingSizes.length,
        });
        if (this.state.mode !== "edit" && this.state.splits.length) {
            items.push({ label: _t("Split locations and bundles"), ok: this.splitsValid });
        }
        if (this.state.purchase.enabled) {
            items.push({ label: _t("Vendor chosen"), ok: !!this.state.purchase.vendor_id });
            const granularity = this.state.purchase.granularity;
            if (granularity === "bundle") {
                items.push({
                    label: _t("Bundle purchase quantity"),
                    ok: this.purchaseBundleQty > 0,
                });
            } else if (granularity === "set") {
                items.push({
                    label: _t("Set purchase quantities"),
                    ok: this.purchaseSetLines().some((line) => line.qty > 0),
                });
            } else {
                items.push({
                    label: _t("Stock quantities entered"),
                    ok: this.stockPieces > 0,
                });
            }
        }
        return items;
    }

    // ── purchase granularity helpers ───────────────────────────────────
    get purchaseBundleQty() {
        const typed = this.num(this.state.purchase.bundle_qty);
        if (typed > 0) {
            return typed;
        }
        const auto = this.bundleProducibleSets;
        return auto === null ? 0 : auto;
    }
    get purchaseBundlePrice() {
        const typed = this.num(this.state.purchase.bundle_price);
        return typed > 0 ? typed : this.bundleCostPerSet;
    }
    purchaseSetLines() {
        return this.state.sets.map((setBlock, index) => {
            const typedQty = this.num(setBlock.po_qty);
            const autoQty = this.producibleSets(setBlock);
            const typedPrice = this.num(setBlock.po_price);
            return {
                index,
                name: setBlock.mode === "existing"
                    ? (setBlock.existing_set ? setBlock.existing_set.name : _t("Existing set"))
                    : (setBlock.name || _t("Set") + " " + (index + 1)),
                qty: typedQty > 0 ? typedQty : (autoQty === null ? 0 : autoQty),
                price: typedPrice > 0 ? typedPrice : this.round2(this.setBaseCost(setBlock)),
            };
        });
    }
    setBaseCost(setBlock) {
        if (setBlock.mode === "existing") {
            return setBlock.existing_set ? this.num(setBlock.existing_set.price) : 0;
        }
        return this.setCostTotal(setBlock);
    }

    get canCreate() {
        return this.validationChecklist.every((item) => item.ok);
    }

    // ── payloads ───────────────────────────────────────────────────────
    componentPayload(component) {
        return {
            role_name: component.role_name,
            variant_id: component.variant_id || false,
            garment_tmpl_id: component.garment_id || false,
            garment_name: component.garment_name || false,
            colour_value_id: component.colour_id || false,
            colour_name: component.colour_name || false,
            size_value_id: component.size_id || false,
            size_name: component.size_name || false,
            price: parseFloat(component.price) || 0,
            cost_price: parseFloat(component.cost_price) || 0,
            ct_prices: this.ctPayload(component.ct_prices),
            quantity: parseFloat(component.quantity) || 1,
            on_hand_qty:
                component.on_hand_qty === "" || component.on_hand_qty === null
                    ? false
                    : parseFloat(component.on_hand_qty),
            on_hand_touched: !!component.on_hand_touched,
        };
    }

    buildPayload() {
        const purchase = this.state.purchase;
        return {
            bundle_name: this.state.bundle.name,
            design_no: (this.state.bundle.design_no || "").trim(),
            bundle_price: parseFloat(this.state.bundle.price) || 0,
            bundle_ct_prices: this.ctPayload(this.state.bundle.ct_prices),
            category_id: this.state.bundle.category_id || false,
            public_categ_ids: this.state.bundle.public_categ_ids || [],
            publish: !!this.state.bundle.publish,
            location_id: this.currentLocationId || false,
            location_splits: this.state.mode === "edit" ? [] : this.state.splits.map((split) => ({
                location_id: split.location_id || false,
                bundles: this.num(split.bundles),
            })),
            draft_id: this.state.draftId || false,
            purchase: {
                enabled: !!purchase.enabled,
                vendor_id: purchase.vendor_id || false,
                date: purchase.date || false,
                ref: purchase.ref || "",
                granularity: purchase.granularity || "piece",
                bundle_qty: this.purchaseBundleQty,
                bundle_price: this.purchaseBundlePrice,
                set_lines: this.purchaseSetLines(),
            },
            sets: this.state.sets.map((setBlock) => {
                if (setBlock.mode === "existing") {
                    return {
                        mode: "existing",
                        existing_set_id: setBlock.existing_set ? setBlock.existing_set.id : false,
                        quantity: parseFloat(setBlock.quantity) || 1,
                    };
                }
                return {
                    mode: setBlock.mode === "edit" ? "edit" : "new",
                    set_bundle_id: setBlock.set_bundle_id || false,
                    template_id: setBlock.template_id || false,
                    set_name: setBlock.name,
                    set_price: parseFloat(setBlock.price) || 0,
                    set_ct_prices: this.ctPayload(setBlock.ct_prices),
                    quantity: parseFloat(setBlock.quantity) || 1,
                    components: setBlock.components.map(
                        (component) => this.componentPayload(component)),
                };
            }),
        };
    }

    // ── drafts ─────────────────────────────────────────────────────────
    buildDraftState() {
        const snapshot = JSON.parse(JSON.stringify({
            v: 2,
            bundle: this.state.bundle,
            sets: this.state.sets,
            locationWarehouseId: this.state.locationWarehouseId,
            locationPath: this.state.locationPath,
            locationId: this.currentLocationId || false,
            splits: this.state.splits,
            purchase: {
                enabled: this.state.purchase.enabled,
                vendor_id: this.state.purchase.vendor_id,
                vendor_name: this.state.purchase.vendor_name,
                date: this.state.purchase.date,
                ref: this.state.purchase.ref,
            },
        }));
        for (const setBlock of snapshot.sets) {
            setBlock.existing_results = [];
            setBlock.dup_open = false;
            for (const component of setBlock.components || []) {
                component.garment_results = [];
                component.garment_open = false;
                component.colour_open = false;
                component.size_open = false;
                component.searching = false;
            }
        }
        return snapshot;
    }
    restoreDraftState(payload) {
        if (!payload || !payload.bundle) {
            this.addSet();
            return;
        }
        Object.assign(this.state.bundle, payload.bundle);
        this.state.sets = (payload.sets || []).map((setBlock) => {
            setBlock.key = nextId();
            for (const component of setBlock.components || []) {
                component.key = nextId();
            }
            return setBlock;
        });
        if (!this.state.sets.length) {
            this.addSet();
        }
        if (payload.locationId && this.locationById[payload.locationId]) {
            this.initLocationFromId(payload.locationId);
        } else if (payload.locationWarehouseId) {
            this.state.locationWarehouseId = payload.locationWarehouseId;
            this.state.locationPath = [];
        }
        this.state.splits = (payload.splits || []).map((split) => ({ ...split, key: nextId() }));
        Object.assign(this.state.purchase, payload.purchase || {});
        for (const setBlock of this.state.sets) {
            for (const component of setBlock.components || []) {
                // Drafts saved before pieces had a manual flag: a typed price
                // is manual, so the customer-type fallback can't overwrite it.
                if (component.price_overridden === undefined) {
                    component.price_overridden = this.num(component.price) > 0;
                }
                this.resolveComponent(component);
            }
        }
    }
    async saveDraft() {
        try {
            const result = await this.orm.call(
                "cc.textile.bundle.composer", "composer_draft_save",
                [this.buildDraftState(), this.state.draftId || false,
                 this.state.bundle.name || false]
            );
            this.state.draftId = result.draft_id;
            this.notification.add(_t("Draft saved. Find it under Bundle Drafts."), {
                type: "success",
            });
        } catch (error) {
            throw error;
        }
    }

    // ── edit mode restore ──────────────────────────────────────────────
    restoreEditState(edit) {
        this.state.mode = "edit";
        this.state.bundleId = edit.bundle_id;
        const bundle = this.state.bundle;
        bundle.name = edit.bundle_name || "";
        bundle.design_no = edit.design_no || "";
        // Keep Quick Generate's design box in step with the header.
        this.state.quick.design = bundle.design_no;
        this.lastHeaderDesign = bundle.design_no;
        this.state.originalDesignNo = bundle.design_no;
        bundle.price = this.round2(edit.bundle_price);
        // A real price loads as manual; a legacy 0 stays on auto so the
        // customer-type fallback can derive it on the next save.
        bundle.price_overridden = this.num(edit.bundle_price) > 0;
        bundle.ct_prices = {};
        bundle.ct_overridden = {};
        for (const ct of this.state.customerTypes) {
            const value = (edit.bundle_ct_prices || {})[ct.id];
            if (value !== undefined && value !== null) {
                bundle.ct_prices[ct.id] = this.round2(value);
                bundle.ct_overridden[ct.id] = true;
            }
        }
        bundle.category_id = edit.category_id || bundle.category_id;
        bundle.public_categ_ids = edit.public_categ_ids || [];
        bundle.publish = !!edit.publish;
        if (edit.location_id) {
            this.initLocationFromId(edit.location_id);
        }
        this.state.stockByLocation = edit.stock_by_location || [];
        this.state.sets = (edit.sets || []).map((setRow) => {
            const setBlock = {
                key: nextId(),
                mode: "edit",
                set_bundle_id: setRow.set_bundle_id,
                shared_count: setRow.shared_count || 0,
                template_id: setRow.template_id || false,
                collapsed: false,
                dup_open: false,
                dup_colour_name: "",
                dup_size_name: "",
                stock_sets: "",
                default_colour_id: false,
                default_colour_name: "",
                default_colour_open: false,
                default_size_id: false,
                default_size_name: "",
                default_size_open: false,
                po_qty: "",
                po_price: "",
                quantity: setRow.quantity || 1,
                existing_set: null,
                existing_query: "",
                existing_results: [],
                existing_searching: false,
                name: setRow.set_name || "",
                price: this.round2(setRow.set_price),
                price_overridden: this.num(setRow.set_price) > 0,
                ct_prices: {},
                ct_overridden: {},
                components: [],
            };
            for (const ct of this.state.customerTypes) {
                const value = (setRow.set_ct_prices || {})[ct.id];
                if (value !== undefined && value !== null) {
                    setBlock.ct_prices[ct.id] = this.round2(value);
                    setBlock.ct_overridden[ct.id] = true;
                }
            }
            setBlock.components = (setRow.components || []).map((row) => {
                const component = this.blankComponent(row.role_name, row.quantity || 1);
                component.variant_id = row.variant_id;
                component.garment_id = row.garment_tmpl_id;
                component.garment_name = row.garment_name || "";
                component.colour_id = row.colour_value_id;
                component.colour_name = row.colour_name || "";
                component.size_id = row.size_value_id;
                component.size_name = row.size_name || "";
                component.price = this.round2(row.price);
                component.price_overridden = this.num(row.price) > 0;
                component.cost_price = this.round2(row.cost_price);
                // A garment shared by several sets (e.g. a dupatta) shows its
                // share here, so the rows add up to the real stock.
                const share = row.on_hand_share ?? row.on_hand_qty;
                component.on_hand_qty = share === null ? "" : share;
                component.on_hand_touched = false;
                component.qty_at_location = row.on_hand_qty;
                component.resolved = {
                    status: "exists",
                    variant_id: row.variant_id,
                    label: row.label || row.garment_name,
                    qty_at_location: row.on_hand_qty,
                };
                for (const ct of this.state.customerTypes) {
                    const value = (row.ct_prices || {})[ct.id];
                    if (value !== undefined && value !== null) {
                        component.ct_prices[ct.id] = this.round2(value);
                        component.ct_overridden[ct.id] = true;
                    }
                }
                return component;
            });
            return setBlock;
        });
        // A saved price that still equals its automatic value loads as auto,
        // so a later Qty/Set or garment price change keeps it up to date.
        for (const setBlock of this.state.sets) {
            if (setBlock.price_overridden
                    && this.round2(this.setBaseTotal(setBlock)) === this.round2(setBlock.price)) {
                setBlock.price_overridden = false;
            }
        }
        if (bundle.price_overridden
                && this.round2(this.bundleBaseTotal()) === this.round2(bundle.price)) {
            bundle.price_overridden = false;
        }
        // Same for the customer-type prices (Retailer, Wholesaler, ...): a
        // saved value equal to its automatic one stays automatic, otherwise
        // a price change in edit would leave the pricelists on the old price.
        const sameAs = (a, b) => this.round2(a) === this.round2(b);
        for (const ct of this.state.customerTypes) {
            for (const setBlock of this.state.sets) {
                if (setBlock.mode === "existing") {
                    continue;
                }
                for (const component of setBlock.components) {
                    if (component.ct_overridden[ct.id]
                            && sameAs(component.ct_prices[ct.id], component.price)) {
                        component.ct_overridden[ct.id] = false;
                    }
                }
                if (setBlock.ct_overridden[ct.id]
                        && sameAs(setBlock.ct_prices[ct.id], this.setCtBaseTotal(setBlock, ct.id))) {
                    setBlock.ct_overridden[ct.id] = false;
                }
            }
            if (bundle.ct_overridden[ct.id]
                    && sameAs(bundle.ct_prices[ct.id], this.bundleCtBaseTotal(ct.id))) {
                bundle.ct_overridden[ct.id] = false;
            }
        }
    }

    get hasManualSetPrices() {
        const anyCt = (overridden) => Object.values(overridden || {}).some(Boolean);
        return anyCt(this.state.bundle.ct_overridden) || this.state.sets.some(
            (setBlock) => setBlock.mode !== "existing"
                && (setBlock.price_overridden || anyCt(setBlock.ct_overridden)));
    }
    /** Drop every manual set/bundle price and recompute them from the garments. */
    recalculatePrices() {
        for (const setBlock of this.state.sets) {
            setBlock.price_overridden = false;
            // Garment-level customer prices stay: those are typed on purpose.
            setBlock.ct_overridden = {};
        }
        this.state.bundle.price_overridden = false;
        this.state.bundle.ct_overridden = {};
        this.recomputeTotals();
    }

    // Duplicate-from-bundle: load like edit, then switch to create semantics.
    restoreCopyState(copy) {
        this.restoreEditState(copy);
        this.state.mode = "create";
        this.state.bundleId = false;
        this.state.originalDesignNo = "";
        this.state.draftId = false;
        this.state.stockByLocation = [];
        for (const setBlock of this.state.sets) {
            setBlock.mode = "new";
            setBlock.set_bundle_id = false;
            setBlock.shared_count = 0;
            for (const component of setBlock.components) {
                component.variant_id = false;
                component.resolved = null;
                component.on_hand_qty = "";
                component.on_hand_touched = false;
                component.qty_at_location = null;
            }
        }
        for (const setBlock of this.state.sets) {
            for (const component of setBlock.components) {
                this.resolveComponent(component);
            }
        }
        this.notification.add(
            _t("Copied from %s. Change size or colour, then create.", copy.bundle_name || ""),
            { type: "info" }
        );
    }

    // ── design number check ────────────────────────────────────────────
    onHeaderDesignInput(ev) {
        const value = ev.target.value;
        const quick = this.state.quick;
        if (!(quick.design || "").trim() || quick.design === this.lastHeaderDesign) {
            quick.design = value;
        }
        this.lastHeaderDesign = value;
        this.state.bundle.design_no = value;
    }

    async checkDesign(design) {
        const value = (design !== undefined ? design : this.state.bundle.design_no || "").trim();
        if (!value) {
            this.state.designCheck = null;
            return null;
        }
        const result = await this.orm.call(
            "cc.textile.bundle.composer", "composer_check_design",
            [value, this.state.mode === "edit" ? this.state.bundleId : false]
        );
        this.state.designCheck = result;
        return result;
    }

    /** Same garments + quantities as an existing active bundle? */
    async findDuplicateBundles() {
        const sets = [];
        for (const setBlock of this.state.sets) {
            if (setBlock.mode === "existing") {
                if (!setBlock.existing_set) {
                    return [];
                }
                sets.push({ set_id: setBlock.existing_set.id, quantity: this.num(setBlock.quantity) || 1 });
                continue;
            }
            const components = [];
            for (const component of setBlock.components || []) {
                if (!component.variant_id) {
                    return []; // a new garment/colour/size: cannot be a duplicate
                }
                components.push([component.variant_id, this.num(component.quantity) || 1]);
            }
            sets.push({ components, quantity: this.num(setBlock.quantity) || 1 });
        }
        if (!sets.length) {
            return [];
        }
        return await this.orm.call(
            "cc.textile.bundle.composer", "composer_check_duplicate", [sets]
        );
    }

    openBundle(bundleId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "cc.textile.bundle",
            res_id: bundleId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    /** Confirm dialog that tells the two buttons apart: "confirm" | "cancel" | "dismiss". */
    askChoice(body, title, labels = {}) {
        return new Promise((resolve) => {
            this.dialog.add(ConfirmationDialog, {
                title,
                body,
                ...labels,
                confirm: () => resolve("confirm"),
                cancel: () => resolve("cancel"),
                dismiss: () => resolve("dismiss"),
            });
        });
    }

    askConfirm(body, title, labels = {}) {
        return new Promise((resolve) => {
            this.dialog.add(ConfirmationDialog, {
                title: title || _t("Please confirm"),
                body,
                ...labels,
                confirm: () => resolve(true),
                cancel: () => resolve(false),
                dismiss: () => resolve(false),
            });
        });
    }

    /** What has no sale price yet: the bundle, sets and garments. */
    get missingPrices() {
        const missing = [];
        if (this.num(this.state.bundle.price) <= 0) {
            missing.push(_t("Bundle price"));
        }
        const seen = new Set();
        for (const setBlock of this.state.sets) {
            if (setBlock.mode === "existing") {
                continue;
            }
            if (this.num(setBlock.price) <= 0) {
                missing.push(setBlock.name || _t("a set"));
            }
            for (const component of setBlock.components || []) {
                const name = (component.garment_name || "").trim();
                if (name && this.num(component.price) <= 0 && !seen.has(name)) {
                    seen.add(name);
                    missing.push(name);
                }
            }
        }
        return missing;
    }

    /**
     * Garment rows without a size. Dupattas are one-size and rows of an
     * already-saved garment (edit mode, variant kept) are left as they are:
     * giving those a size would create a new product.
     */
    get missingSizes() {
        const missing = [];
        for (const setBlock of this.state.sets) {
            if (setBlock.mode === "existing") {
                continue;
            }
            for (const component of setBlock.components || []) {
                const kept = setBlock.mode === "edit" && component.variant_id;
                if (kept || this.isDupattaRole(component)
                        || (component.size_name || "").trim()) {
                    continue;
                }
                missing.push(component.garment_name || component.role_name || _t("a garment"));
            }
        }
        return [...new Set(missing)];
    }

    shortList(names) {
        return names.slice(0, 6).join(", ") +
            (names.length > 6 ? _t(" and %s more", names.length - 6) : "");
    }

    // ── create / update / save & new ───────────────────────────────────
    resetState() {
        this.state.mode = "create";
        this.state.bundleId = false;
        this.state.draftId = false;
        this.state.designCheck = null;
        this.state.originalDesignNo = "";
        this.state.stockByLocation = [];
        this.confirmedDesign = "";
        this.lastHeaderDesign = "";
        const bundle = this.state.bundle;
        bundle.name = "";
        bundle.design_no = "";
        bundle.price = 0;
        bundle.price_overridden = false;
        bundle.ct_prices = {};
        bundle.ct_overridden = {};
        bundle.publish = false;
        this.state.purchase.enabled = false;
        this.state.purchase.vendor_id = false;
        this.state.purchase.vendor_name = "";
        this.state.purchase.ref = "";
        this.state.purchase.granularity = "bundle";
        this.state.purchase.bundle_qty = "";
        this.state.purchase.bundle_price = "";
        this.state.splits = [];
        this.state.sets = [];
        this.addSet();
        this.recomputeTotals();
    }

    notifyIncomplete() {
        const missing = this.validationChecklist.filter((item) => !item.ok);
        this.notification.add(
            _t("Complete these first: ") +
                missing.map((item) => item.label).join(", "),
            { type: "danger" }
        );
    }

    async createBundle(stay = false) {
        if (!this.canCreate || this.state.saving) {
            this.notifyIncomplete();
            return;
        }
        const design = (this.state.bundle.design_no || "").trim();
        const duplicates = await this.findDuplicateBundles();
        if (duplicates.length) {
            const existing = duplicates[0];
            const choice = await this.askChoice(
                _t("This exact bundle already exists: %s (%s)%s. Building it again makes a duplicate product on the website and in sales.",
                    existing.name, existing.code,
                    existing.sizes ? " · " + existing.sizes : ""),
                _t("Bundle already exists"),
                { confirmLabel: _t("Create anyway"), cancelLabel: _t("Open existing") }
            );
            if (choice === "cancel") {
                this.openBundle(existing.id);
                return;
            }
            if (choice !== "confirm") {
                return;
            }
            // Already confirmed: don't ask the softer "design used" question too.
            this.confirmedDesign = design;
        }
        if (design && design.toLowerCase() !== this.confirmedDesign.toLowerCase()) {
            const check = await this.checkDesign(design);
            const count = check ? check.bundles.length : 0;
            if (check && (count || check.garments.length)) {
                const ok = await this.askConfirm(
                    _t("Design %s is already used in %s bundle(s). Build it again anyway?",
                        design, count));
                if (!ok) {
                    return;
                }
            }
            this.confirmedDesign = design;
        }
        this.state.saving = true;
        try {
            const action = await this.orm.call(
                "cc.textile.bundle.composer", "composer_create", [this.buildPayload()]
            );
            this.notification.add(_t("Bundle created."), { type: "success" });
            if (stay) {
                this.state.saving = false;
                this.resetState();
                this.refreshLocationInfo();
            } else {
                this.action.doAction(action);
            }
        } catch (error) {
            this.state.saving = false;
            throw error;
        }
    }

    async saveAndNew() {
        await this.createBundle(true);
    }

    async updateBundle() {
        if (!this.canCreate || this.state.saving) {
            this.notifyIncomplete();
            return;
        }
        const newDesign = (this.state.bundle.design_no || "").trim();
        const oldDesign = (this.state.originalDesignNo || "").trim();
        if (newDesign && oldDesign && newDesign.toLowerCase() !== oldDesign.toLowerCase()) {
            const check = await this.checkDesign(newDesign);
            if (check && (check.bundles.length || check.garments.length)) {
                this.notification.add(
                    _t("Design %s already exists — pick another number", newDesign),
                    { type: "danger" }
                );
                return;
            }
            const shared = check ? check.shared_bundles || [] : [];
            const body = shared.length
                ? _t("Changing the design number renames this bundle's sets and garments from %s to %s. %s other bundle(s) use the same garments and will be renamed too: %s. Continue?",
                    oldDesign, newDesign, shared.length, shared.map((b) => b.name).join(", "))
                : _t("Rename design %s to %s for this bundle, its sets and garments?",
                    oldDesign, newDesign);
            if (!(await this.askConfirm(body))) {
                return;
            }
        }
        this.state.saving = true;
        try {
            const action = await this.orm.call(
                "cc.textile.bundle.composer", "composer_update",
                [this.state.bundleId, this.buildPayload()]
            );
            this.notification.add(_t("Bundle updated."), { type: "success" });
            this.action.doAction(action);
        } catch (error) {
            this.state.saving = false;
            throw error;
        }
    }
}

registry.category("actions").add("cc_textile_bundle_composer", CcTextileBundleComposer);
