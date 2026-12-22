function check(ok, message) {
    if (!ok) throw new Error(message);
}

function counter_updates_in_browser(host, wasm) {
    const app = new WebAssembly.Instance(wasm).exports;
    const stop = mount(host, app);
    const button = host.querySelector("button");
    const span = button.querySelector("span");
    const text = span.firstChild;
    check(button.textContent === "Count 0", "initial counter");
    text.dispatchEvent(new Event("click", {bubbles: true}));
    check(button.textContent === "Count 0", "text targets do not trigger ancestor handlers");
    const observer = new MutationObserver(() => {});
    observer.observe(host, {childList: true, characterData: true, subtree: true});
    span.click(); // The handler belongs to the button, not the span.
    const writes = observer.takeRecords();
    observer.disconnect();
    check(host.textContent === "Count 1", "counter click");
    check(writes.length === 1 && writes[0].target === text, "one existing text node changed");

    // A new descendant with its own handler must win. Only one app receives it.
    const other = new WebAssembly.Instance(wasm).exports;
    const detach = mount(span, other);
    span.querySelector("button").click();
    check(span.textContent === "Count 1", "nested event");
    detach();
    check(span.firstChild === text, "nested unmount restored parent content");

    const second = mount(span, other);
    button.click(); // The parent now needs to update the nested host's contents.
    check(!other.ui_bytes(1) && span.firstChild === text && text.data === "2", "parent resumed");
    second();

    mount(span, other);
    const orphan = span.firstChild;
    stop();
    orphan.click();
    check(!other.ui_bytes(1) && !span.querySelector("button"), "nested app released with parent");
    check(!host.firstChild && !app.ui_bytes(1), "unmount released the page");
    const again = mount(host, app);
    stop(); // A stale disposer cannot tear down the new app.
    host.firstChild.click();
    check(host.textContent === "Count 1", "one listener after remount");
    again();

    // Discarding a branch must also retire any apps mounted below it.
    for (const patch of [["remove", [], 0], ["replace", [0], "new"]]) {
        host.replaceChildren(build(host.ownerDocument, ["div", {}, [["section", {}, [["p", {}, []]]]]]));
        const nested = host.querySelector("p");
        mount(nested, other);
        apply(host, patch);
        check(!other.ui_bytes(1) && !nested.firstChild, "discarded branch released its app");
    }
    host.replaceChildren();
}

// The chart of `an_svg_chart_renders_with_svg_names_and_namespaces` in
// stack/ui: built from a frame, and parsed from the markup the server sends.
function svg_chart_builds_in_its_namespace(host) {
    const SVG_NS = "http://www.w3.org/2000/svg", HTML_NS = "http://www.w3.org/1999/xhtml";
    const XLINK_NS = "http://www.w3.org/1999/xlink";
    const bar = height => ["rect", {x: "10", y: "0", width: "30", height, fill: "url(#fill)"}, []];
    const tree = height => ["figure", {}, [["svg", {xmlns: SVG_NS, viewBox: "0 0 100 50", preserveAspectRatio: "none"}, [
        ["defs", {}, [["linearGradient", {id: "fill", gradientUnits: "userSpaceOnUse"}, [
            ["stop", {offset: "0", "stop-color": "#f74c00"}, []]]]]],
        bar(height),
        ["rect", {x: "60", y: "0", width: "30", height: "20"}, []],
        ["a", {"xlink:href": "#total"}, [["text", {x: "50", y: "48", textLength: "40"}, ["Sales"]]]],
        ["foreignObject", {width: "100", height: "10"}, [["p", {}, ["2026"]]]],
    ]]]];
    const markup = '<figure><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50" preserveAspectRatio="none">' +
        '<defs><linearGradient id="fill" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#f74c00"></stop></linearGradient></defs>' +
        '<rect x="10" y="0" width="30" height="40" fill="url(#fill)"></rect><rect x="60" y="0" width="30" height="20"></rect>' +
        '<a xlink:href="#total"><text x="50" y="48" textLength="40">Sales</text></a>' +
        '<foreignObject width="100" height="10"><p>2026</p></foreignObject></svg></figure>';
    const parsed = document.createElement("div");
    parsed.innerHTML = markup;
    host.replaceChildren(document.createTextNode(""));
    apply(host, ["replace", [], tree("40")]);
    const describe = root => [...root.querySelectorAll("*")].map(node =>
        [node.localName, node.namespaceURI, ...[...node.attributes].map(a => `${a.namespaceURI} ${a.name}=${a.value}`)].join(" "));
    const built = describe(host), read = describe(parsed);
    check(JSON.stringify(built) === JSON.stringify(read), "built and parsed SVG differ:\n" + built.join("\n") + "\n--\n" + read.join("\n"));
    const svg = host.querySelector("svg");
    check(svg.namespaceURI === SVG_NS && svg.querySelector("linearGradient")?.namespaceURI === SVG_NS, "svg namespace");
    check(svg.querySelector("foreignObject p").namespaceURI === HTML_NS, "foreignObject holds HTML");
    check(svg.querySelector("a").getAttributeNS(XLINK_NS, "href") === "#total", "xlink:href in its namespace");
    check(svg.viewBox.baseVal.width === 100 && svg.querySelector("text").textLength.baseVal.value === 40, "camelCase attributes take effect");
    // An attribute bound to a signal changes in place: the bar grows.
    const rect = svg.querySelector("rect");
    apply(host, ["attrs", [0, 1], bar("45")[1]]);
    check(svg.querySelector("rect") === rect && rect.height.baseVal.value === 45, "bar height updated in place");
    // Nodes inserted into the SVG later are SVG too.
    apply(host, ["insert", [0], 2, ["circle", {r: "3"}, []]]);
    check(svg.childNodes[2].namespaceURI === SVG_NS && svg.childNodes[2].r.baseVal.value === 3, "inserted circle is SVG");
    host.replaceChildren();
}

// The parser's other HTML integration points, SVG `title` and `desc`, hold
// HTML too. It puts `xml:lang` and the like in their namespaces only on SVG
// nodes: on an HTML node they are plain names.
function svg_integration_points_and_html_attributes(host) {
    const tree = ["div", {}, [
        ["svg", {}, [
            ["title", {}, [["b", {}, ["x"]]]],
            ["desc", {}, [["span", {}, ["y"]], ["svg", {}, [["g", {}, []]]]]],
            ["a", {"xlink:href": "#a", "xml:space": "preserve"}, [["text", {}, [["tspan", {}, ["t"]]]]]],
        ]],
        ["p", {"xml:lang": "fr", "xmlns": "http://www.w3.org/1999/xhtml", "xlink:href": "#b"}, ["z"]],
    ]];
    const markup = '<div><svg><title><b>x</b></title><desc><span>y</span><svg><g></g></svg></desc>' +
        '<a xlink:href="#a" xml:space="preserve"><text><tspan>t</tspan></text></a></svg>' +
        '<p xml:lang="fr" xmlns="http://www.w3.org/1999/xhtml" xlink:href="#b">z</p></div>';
    const parsed = document.createElement("div");
    parsed.innerHTML = markup;
    const describe = root => [...root.querySelectorAll("*")].map(node =>
        [node.localName, node.namespaceURI, ...[...node.attributes].map(a => `${a.namespaceURI} ${a.name}=${a.value}`)].join(" "));
    host.replaceChildren(document.createTextNode(""));
    apply(host, ["replace", [], tree]);
    const built = describe(host), read = describe(parsed);
    check(JSON.stringify(built) === JSON.stringify(read), "built and parsed differ:\n" + built.join("\n") + "\n--\n" + read.join("\n"));
    // Nodes inserted later follow the same rule as nodes built at once.
    apply(host, ["insert", [0, 0, 0], 1, ["i", {"xml:lang": "de"}, []]]);
    const late = host.querySelector("title i");
    check(late.namespaceURI === "http://www.w3.org/1999/xhtml" && late.getAttributeNode("xml:lang").namespaceURI === null,
        "inserted into a title: HTML with plain attribute names");
    host.replaceChildren();
}

function patch_kinds_preserve_nodes(host) {
    host.replaceChildren(document.createTextNode(""));
    apply(host, ["replace", [], ["section", {}, ["a", ["input", {id: "old"}, []]]]]);
    const list = host.firstChild;
    const field = list.lastChild;
    field.value = "edited";
    field.focus();
    apply(host, ["move", [], 1, 0]);
    check(list.firstChild === field && document.activeElement === field, "identity and focus");
    apply(host, ["attrs", [0], {title: "日本語"}]);
    check(!field.hasAttribute("id") && field.title === "日本語", "attribute update");
    apply(host, ["insert", [], 1, ["b", {}, ["<i>⚙</i>"]]]);
    check(list.querySelector("b").firstChild.data === "<i>⚙</i>", "literal text");
    apply(host, ["move", [], 0, 2]);
    apply(host, ["remove", [], 1]);
    check(list.lastChild === field && field.value === "edited", "forward move and removal");
    check(list.textContent === "<i>⚙</i>" && list.childNodes.length === 2, "final tree");

    // Exercise the insertBefore fallback even on browsers with moveBefore.
    const shadow = host.appendChild(document.createElement("div")).attachShadow({mode: "open"});
    shadow.appendChild(list);
    list.moveBefore = undefined;
    field.focus();
    field.setSelectionRange(1, 4, "backward");
    apply(shadow, ["move", [], 1, 0]);
    check(shadow.activeElement === field && list.firstChild === field && field.value === "edited" &&
          field.selectionStart === 1 && field.selectionEnd === 4 && field.selectionDirection === "backward",
          "fallback preserves focus and selection in a shadow root");
    host.replaceChildren();

    // A changed value can clear a draft after submit. A matching echo
    // or an unrelated patch must leave the user's edit alone.
    host.appendChild(build(document, ["input", {value: "old"}, []]));
    const input = host.firstChild;
    input.focus();
    input.value = "draft";
    input.setSelectionRange(1, 3);
    apply(host, ["attrs", [], {value: "old", title: "editing"}]);
    check(input.value === "draft", "unchanged default preserves edits");
    apply(host, ["attrs", [], {value: "draft"}]);
    check(input.selectionStart === 1 && input.selectionEnd === 3, "echo preserves selection");
    apply(host, ["attrs", [], {value: ""}]);
    check(input.value === "" && input.defaultValue === "", "clear a dirty input");
    apply(host, ["attrs", [], {value: "ignored", type: "file"}]);
    check(input.type === "file" && input.value === "", "never assign a file path");
    host.replaceChildren();
}

// A custom element can send input from inside setAttribute. Ignore it
// while the DOM still has a mix of old and new node positions.
function rendering_cannot_trigger_another_dispatch(host) {
    customElements.define("step-box", class extends HTMLElement {
        static observedAttributes = ["data-step"];
        attributeChangedCallback(name, before, value) {
            if (value === "1") this.dispatchEvent(new Event("input", {bubbles: true}));
        }
    });
    const memory = new WebAssembly.Memory({initial: 1});
    const bytes = new Uint8Array(memory.buffer);
    const put = value => new TextEncoder().encodeInto(JSON.stringify(value), bytes).written;
    const attrs = step => ({"data-on-click": "add", "data-on-input": "add", "data-step": String(step)});
    let step = 0;
    let depth;
    const stop = mount(host, {
        memory,
        ui_bytes: () => 0,
        ui_start: () => put(["step-box", attrs(0), ["0"]]),
        ui_event() {
            depth = new DataView(memory.buffer).getUint32(4, true);
            step++;
            return put([false, false, [["attrs", [], attrs(step)], ["text", [0], String(step)]]]);
        },
        ui_stop() {},
    });
    host.firstChild.click();
    check(host.firstChild.dataset.step === "1" && host.textContent === "1", "atomic frame");
    host.firstChild.dispatchEvent(new Event("input", {bubbles: true}));
    check(host.firstChild.dataset.step === "2" && host.textContent === "2", "input after frame");
    const shadow = host.firstChild.attachShadow({mode: "open"});
    shadow.appendChild(document.createElement("button")).click();
    check(step === 3 && depth === 0, "the custom element is the target in the app tree");
    stop();
}

function hydrate_and_click(host, wasm) {
    const instance = () => new WebAssembly.Instance(wasm).exports;
    const original = host.cloneNode(true);
    const title = host.querySelector("h1");
    const field = host.querySelector("input");
    const button = host.querySelector("button");
    const count = button.firstChild;
    field.value = "in progress";
    field.focus();
    field.setSelectionRange(2, 5);
    const writes = new MutationObserver(() => {});
    writes.observe(host, {subtree: true, childList: true, attributes: true, characterData: true});
    const stop = mount(host, instance(), {hydrate, report: (_, why) => { throw new Error(why); }});
    check(!writes.takeRecords().length, "no DOM writes during hydration");
    check(title.textContent === 'Ü & "🐍" <b>名</b>' && !title.querySelector("b"), "server data");
    check(document.activeElement === field && field.value === "in progress" &&
          field.selectionStart === 2 && field.selectionEnd === 5, "early edit and selection");
    button.click();
    const updates = writes.takeRecords();
    writes.disconnect();
    check(updates.length === 1 && updates[0].target === count && count.data === "42",
          "one update from the restored count");
    field.dispatchEvent(new KeyboardEvent("keydown", {bubbles: true, key: "Enter"}));
    check(title.textContent === "in progress", "app received the edit made before hydration");
    stop();

    function repair(corrupt, expected) {
        const copy = original.cloneNode(true);
        const live = copy.querySelector("button");
        corrupt(copy.firstChild);
        const issues = [];
        const detach = mount(copy, instance(), {hydrate, report: (path, why) =>
            issues.push(path.join(".") + " " + why)});
        check(issues.length === 1 && issues[0] === expected, "reported " + issues);
        check(copy.isEqualNode(original) && copy.querySelector("button") === live, "local repair");
        live.click();
        check(live.textContent === "42", "repaired button");
        detach();
    }
    repair(root => root.querySelector("input").remove(), "1 missing child");
    repair(root => root.firstChild.after(document.createElement("i")), "1 extra child");
    repair(root => root.lastChild.setAttribute("data-on-click", "wrong"), "2 different attributes");
    repair(root => root.firstChild.firstChild.data = "wrong", "0.0 different text");
    repair(root => root.firstChild.replaceWith(document.createElement("h2")), "0 different node");

    // A different form control can hold a draft for a completely
    // different field. It must not be reused or replayed to this app.
    for (const attr of ["id", "name", "form", "type"]) {
        const copy = original.cloneNode(true);
        const old = copy.querySelector("input");
        const neighbor = copy.querySelector("button");
        old.setAttribute(attr, attr === "type" ? "password" : "old");
        old.value = "unrelated";
        const issues = [];
        const detach = mount(copy, instance(), {hydrate, report: path => issues.push(path)});
        const fresh = copy.querySelector("input");
        check(fresh !== old && fresh.value === "" && copy.querySelector("button") === neighbor,
              "repair only the mismatched field: " + attr);
        check(issues.length === 1 && issues[0].join(".") === "1", "field mismatch reported");
        fresh.dispatchEvent(new KeyboardEvent("keydown", {bubbles: true, key: "Enter"}));
        check(copy.querySelector("h1").textContent === "", "no draft from another field");
        detach();
    }

    const broken = original.cloneNode(true);
    broken.setAttribute("data-ui-state", "null");
    const old = broken.firstChild;
    let rejected = false;
    try { mount(broken, instance(), {hydrate}); } catch (e) {
        rejected = e.message.includes("invalid server state");
    }
    check(rejected && broken.firstChild === old, "invalid snapshot leaves the server view visible");
}

function hydrate_joined_text(host, wasm) {
    const button = host.querySelector("button");
    const title = host.querySelector("h1");
    const first = button.firstChild;
    check(!title.firstChild && first.data === "🐍 41", "parser joined adjacent text");
    const app = new WebAssembly.Instance(wasm).exports;
    const stop = mount(host, app, {hydrate, report: (_, why) => { throw new Error(why); }});
    check(title.firstChild.data === "" && first.data === "🐍 ", "text boundaries restored");
    const last = button.lastChild;
    button.click();
    check(button.firstChild === first && last.data === "42" && button.textContent === "🐍 42",
          "patch reached the second text node");
    stop();
}

function initial_edits_follow_input_rules() {
    const root = document.createElement("form");
    root.setAttribute("data-on-input", "edit");
    const text = root.appendChild(document.createElement("input"));
    const multi = root.appendChild(document.createElement("textarea"));
    const secret = root.appendChild(document.createElement("input"));
    secret.type = "password";
    secret.value = "private";
    text.defaultValue = "blue\nberry";
    multi.defaultValue = "blue\r\nberry";
    check(!editedFields(root).length, "normalized defaults are not edits");
    text.setAttribute("data-on-input", "edit");
    multi.setAttribute("data-on-input", "edit");
    check(!editedFields(root).length, "bound defaults are unchanged");
    text.removeAttribute("data-on-input");
    multi.removeAttribute("data-on-input");
    text.value = "";
    multi.value = "tea";
    const edits = editedFields(root);
    check(edits.length === 2 && edits[0] === text && edits[1] === multi, "delegate early edits");

    // A suggestion must not overwrite an edit, but a different control
    // must not receive the old draft even if its DOM node survives.
    const changes = [{value: "suggestion"}, {id: "new"}, {name: "new"}, {form: "new"},
                     {type: "password"}, {"data-on-input": "other"}];
    const fields = changes.map(() => root.appendChild(document.createElement("input")));
    for (const field of fields) field.value = "my draft";
    const host = document.createElement("div");
    host.appendChild(root);
    const memory = new WebAssembly.Memory({initial: 1});
    const bytes = new Uint8Array(memory.buffer);
    const values = [];
    let length;
    const stop = mount(host, {
        memory,
        ui_bytes(n) { length = n; return 0; },
        ui_event() {
            // Skip kind, depth and the single child index.
            values.push(new TextDecoder().decode(bytes.subarray(12, length)));
            const patches = values.length === 1
                ? changes.map((attrs, i) => ["attrs", [3 + i], attrs]) : [];
            return new TextEncoder().encodeInto(JSON.stringify([false, false, patches]), bytes).written;
        },
        ui_stop() {},
    }, {hydrate: editedFields});
    check(values.join("|") === "|tea|my draft" && fields[0].value === "my draft", "pending draft");
    check(fields.slice(1).every(field => field.value === ""), "no draft after rebinding");
    stop();
}

function controlled_profile(host, wasm) {
    const app = new WebAssembly.Instance(wasm).exports;
    let stop = mount(host, app);
    const form = host.firstChild;
    const original = form.cloneNode(true);
    const {name, alerts, plan, region, notes} = form.elements;
    const edit = field => field.dispatchEvent(new Event("input", {bubbles: true}));
    const submit = form => {
        const send = new Event("submit", {bubbles: true, cancelable: true});
        check(!form.dispatchEvent(send), "the form kept the current page");
        return form.querySelector("output").textContent;
    };
    check(!submit(form) && name.getAttribute("aria-invalid") === "true", "missing name");
    const error = document.getElementById(name.getAttribute("aria-describedby"));
    check(error?.textContent === "Enter your name." && error.previousSibling === name.labels[0], "error outside label");
    name.focus();
    name.value = "Ada";
    name.setSelectionRange(1, 2, "backward");
    edit(name);
    check(document.activeElement === name && name.selectionStart === 1 && name.selectionEnd === 2 &&
          name.selectionDirection === "backward" && !error.isConnected, "edit echo and error recovery");
    plan[1].click();
    check(!submit(form) && alerts.hasAttribute("aria-invalid"), "cross-field error");
    alerts.click();
    region.value = "us";
    edit(region);
    notes.value = "One\n<two>";
    edit(notes);
    check(submit(form) === "Ada | true | team | us | One\n<two>", "all five values");

    // A patch during composition must not replace the live draft.
    name.dispatchEvent(new CompositionEvent("compositionstart", {bubbles: true}));
    name.value = "作";
    edit(name);
    form.querySelector("[type=button]").click();
    check(name.value === "作" && !notes.value && region.value === "eu" &&
          !alerts.checked && plan[0].checked, "reset dirty controls except the active composition");
    name.value = "作者";
    name.dispatchEvent(new CompositionEvent("compositionend", {bubbles: true}));
    check(submit(form) === "作者 | false | personal | eu | ", "commit final composition");
    stop();

    // Use the same initial Wasm frame as the client view. Hydrate a
    // pre-edited server tree, including a choice that moved or disappeared.
    const client = {...app, ui_seed: () => 0, ui_hydrate: app.ui_start};
    host.setAttribute("data-ui-state", "");
    for (const change of ["same", "renamed", "removed", "moved"]) {
        const page = host.appendChild(original.cloneNode(true));
        const {name, alerts, plan, region, notes} = page.elements;
        if (change === "removed" || change === "moved") {
            // An extra server option will be removed during reconciliation.
            const label = plan[1].parentNode;
            label.after(label.cloneNode(true));
            region.appendChild(region.options[1].cloneNode(true));
        }
        if (change !== "same") {
            notes.setAttribute("data-on-input", "old:notes");
            const index = change === "removed" ? 2 : 1;
            plan[index].value = region.options[index].value = "retired";
        }
        name.value = "Early";
        alerts.checked = true;
        plan[plan.length - 1].checked = true;
        region.selectedIndex = region.length - 1;
        notes.value = "Draft";
        check(editedFields(host).length === 5, "one edit per early control");
        stop = mount(host, client, {hydrate, report() {}});
        const kept = change === "same" || change === "moved";
        const expected = ["Early", true, kept ? "team" : "personal", kept ? "us" : "eu",
                          change === "same" ? "Draft" : ""];
        check(submit(page) === expected.join(" | "), "early edits: " + change);
        stop();
    }
    host.removeAttribute("data-ui-state");

    // Refusing an edit may produce no patches. Restore the signal value,
    // including the other radio implicitly unchecked by a browser click.
    const memory = new WebAssembly.Memory({initial: 1});
    const bytes = new Uint8Array(memory.buffer);
    const put = data => new TextEncoder().encodeInto(JSON.stringify(data), bytes).written;
    const attrs = {"data-ui-field": "", "data-on-input": "edit"};
    const radio = {...attrs, type: "radio", name: "group"};
    stop = mount(host, {
        memory, ui_bytes: () => 0, ui_stop() {},
        ui_start: () => put(["form", {}, [
            ["input", {...attrs, value: "old"}, []],
            ["input", {...attrs, type: "checkbox"}, []],
            ["input", {...radio, checked: ""}, []], ["input", radio, []],
            ["select", attrs, [["option", {selected: ""}, ["A"]], ["option", {}, ["B"]]]],
            ["textarea", attrs, ["old"]],
        ]]),
        ui_event: () => put([false, false, []]),
    });
    const [text, box, a, b, select, area] = host.firstChild.elements;
    for (const field of [text, select, area]) {
        field.value = "B";
        edit(field);
    }
    box.click();
    b.click();
    check(text.value === "old" && !box.checked && a.checked && !b.checked &&
          select.value === "A" && area.value === "old", "refused edits restored");
    stop();
}

// Issue #351: an app uses a third-party custom element and its custom event,
// and is itself exported as a custom element that plain HTML uses.
async function custom_elements_in_and_out(wasm) {
    // A third-party element whose event neither bubbles nor leaves a shadow root.
    customElements.define("x-dial", class extends HTMLElement {
        turn(value) {
            this.dispatchEvent(new CustomEvent("dial-change", {detail: {value}}));
        }
    });
    const instances = [];
    define("rattle-dial", () => {
        const app = new WebAssembly.Instance(wasm).exports;
        instances.push(app);
        return app;
    }, {attributes: ["value"]});
    const holder = document.createElement("section");
    holder.innerHTML = '<rattle-dial value="3"></rattle-dial><rattle-dial></rattle-dial>';
    const [first, second] = holder.querySelectorAll("rattle-dial");
    const started = [first, second].map(el => new Promise(done => el.addEventListener("ui-ready", done, {once: true})));
    document.body.append(holder);
    await Promise.all(started);
    const inside = el => [el.shadowRoot.querySelector("x-dial"), el.shadowRoot.querySelector("output")];
    const [dial, output] = inside(first);
    check(output.textContent === "3" && dial.getAttribute("value") === "3", "attribute reached the app");
    check(inside(second)[1].textContent === "0", "each element has its own app");

    const got = [];
    holder.addEventListener("value-change", event => got.push([event.target, event.detail.value]));
    dial.turn(7);
    check(output.textContent === "7" && dial.getAttribute("value") === "7", "custom event reached the app");
    check(got.length === 1 && got[0][0] === first && got[0][1] === 7, "app emitted out of its element");
    check(inside(second)[1].textContent === "0", "the other app did not see it");

    first.setAttribute("value", "9");
    check(output.textContent === "9" && got.length === 1, "attribute change, nothing emitted");
    first.removeAttribute("value");
    check(output.textContent === "0", "a removed attribute arrives as null");

    holder.prepend(second); // A move keeps the app and its state.
    await Promise.resolve();
    const [otherDial, otherOutput] = inside(second);
    otherDial.turn(4);
    check(otherOutput.textContent === "4" && got.at(-1)[0] === second, "moved element still runs");

    first.remove();
    await Promise.resolve();
    check(!instances[0].ui_bytes(1) && instances[1].ui_bytes(1), "removing an element stops only its app");
    holder.remove();
}

async function scripts_talk_both_ways(wasm) {
    const host = document.createElement("section");
    document.body.append(host);
    const unmount = mount(host, new WebAssembly.Instance(wasm).exports);
    const log = () => Array.from(host.querySelectorAll("li"), li => li.textContent);
    const settled = async count => {
        // Every step is a microtask: no timer, so the page is still loading.
        for (let i = 0; i < 1000 && log().length < count; i++) await Promise.resolve();
    };
    host.querySelector("#ask").click();
    check(log().length === 0, "a snippet waits until the event is handled");
    await settled(1);
    check(JSON.stringify(log()) === JSON.stringify(['sum {"result":42}']), "a snippet's value came back: " + log());
    host.querySelector("#count").click();
    await settled(5);
    check(JSON.stringify(log().slice(1)) === JSON.stringify([
        'count {"message":1}', 'count {"message":2}', 'count {"message":3}', 'count {"result":"thanks"}',
    ]), "three messages, the app's reply, then the result: " + log());
    host.querySelector("#fail").click();
    await settled(6);
    check(log()[5] === 'sum {"error":"nope"}', "a snippet that throws says why: " + log());
    host.querySelector("#again").click();
    await settled(11);
    const again = log().slice(6);
    check(again.length === 5 && again.includes('count {"result":"early"}') && again.at(-1) === 'count {"result":"thanks"}',
        "a channel's newer snippet keeps it when the older one ends: " + again);
    unmount();
    host.remove();
}

// What a component logs reaches the console once, source and message as
// %s arguments, or the `log` option when the page gives one.
function logs_reach_the_console(host, wasm) {
    const seen = [];
    const saved = {debug: console.debug, warn: console.warn};
    console.debug = (...args) => seen.push(["debug", ...args]);
    console.warn = (...args) => seen.push(["warn", ...args]);
    try {
        const stop = mount(host, new WebAssembly.Instance(wasm).exports);
        host.querySelector("button").click();
        stop();
    } finally {
        Object.assign(console, saved);
    }
    check(JSON.stringify(seen) === JSON.stringify([
        ["debug", "%s: %s", "view", "shown 0"],
        ["warn", "%s: %s", "chatty", "count %c1"],
        ["debug", "%s: %s", "view", "shown 1"],
    ]), "console got " + JSON.stringify(seen));

    const records = [];
    const stop = mount(host, new WebAssembly.Instance(wasm).exports, {log: (...r) => records.push(r)});
    host.querySelector("button").click();
    host.querySelector("button").click();
    stop();
    check(JSON.stringify(records) === JSON.stringify([
        ["debug", "view", "shown 0"],
        ["warn", "chatty", "count %c1"], ["debug", "view", "shown 1"],
        ["warn", "chatty", "count %c2"], ["debug", "view", "shown 2"],
    ]), "log option got " + JSON.stringify(records));
}

// ui_web::js: a fetch the app awaits, a page timer that calls back into
// it, and a call with JSON arguments, each answer read on the Rust side.
async function rust_calls_javascript_and_hears_back(wasm) {
    const host = document.createElement("section");
    document.body.append(host);
    const unmount = mount(host, new WebAssembly.Instance(wasm).exports);
    const log = () => Array.from(host.querySelectorAll("li"), li => li.textContent);
    const settled = async count => {
        for (let i = 0; i < 200 && log().length < count; i++) await new Promise(done => setTimeout(done, 5));
    };
    host.querySelector("#load").click();
    check(log().length === 0, "a fetch starts after the event is handled");
    await settled(1);
    check(log()[0] === "load 200 hello there", "the fetch came back as a response: " + log());
    host.querySelector("#tick").click();
    await settled(5);
    check(JSON.stringify(log().slice(1)) === JSON.stringify([
        "tick message 1", "tick message 2", "tick message 3", "tick done 3",
    ]), "the timer called back three times, then ended: " + log());
    host.querySelector("#max").click();
    await settled(6);
    check(log()[5] === "max done 5", "Math.max got the JSON arguments: " + log());
    host.querySelector("#missing").click();
    await settled(7);
    check(log()[6] === "max failed Cannot", "a missing function fails with its reason: " + log());
    unmount();
    host.remove();
}

// examples/portal.rs: a dialog in #dialogs, outside the app, and a menu
// from inside it at the end of the body.
function portals_draw_elsewhere_and_stay_in_the_tree(wasm, markup) {
    const outer = document.createElement("div");
    const host = document.createElement("div");
    const dialogs = document.createElement("div");
    dialogs.id = "dialogs";
    outer.append(host, dialogs);
    document.body.append(outer);
    const $ = name => document.getElementById(name);
    const shown = () => host.querySelector("output").textContent;
    const start = () => mount(host, new WebAssembly.Instance(wasm).exports);
    const left = () => document.querySelectorAll("ui-portal-content").length;

    let stop = start();
    $("toggle").click();
    const dialog = dialogs.querySelector("dialog");
    check(dialog && !host.querySelector("dialog"), "the dialog is in its target only");
    check(host.querySelector("ui-portal").getBoundingClientRect().height === 0, "the portal takes no room");
    const before = shown();
    $("name").value = "Ada";
    $("name").dispatchEvent(new Event("input", {bubbles: true}));
    check(shown() === before.replace(/^/, "Ada"), "an input in a portal reaches the app: " + shown());
    dialogs.querySelector("li").click();
    check(shown() === "Ada 2", "a click bubbles to the portal's parent in the tree: " + shown());
    $("stay").click();
    check(shown() === "Ada 2", "and can be stopped on the way");

    // Rows are moved and added inside the wrapper, as anywhere else.
    const [first, second] = dialogs.querySelectorAll("li");
    $("swap").click();
    $("add").click();
    const rows = dialogs.querySelectorAll("li");
    check(rows[0] === second && rows[1] === first && rows[2].textContent === "row 2", "moved and added rows");

    // A portal in a portal.
    $("menu").click();
    const menu = document.querySelector("menu");
    check(menu.parentNode.parentNode === document.body, "the menu is at the end of the body");
    const clicks = Number(shown().split(" ")[1]);
    menu.click();
    check(shown() === "Ada " + (clicks + 1), "its click bubbles through both, once: " + shown());

    // Another target moves the same nodes, with the focus and the draft.
    $("name").focus();
    $("elsewhere").click();
    check(dialog.parentNode.parentNode === document.body && dialog.isConnected, "the same dialog in its new target");
    check(document.activeElement === $("name") && $("name").value === "Ada", "focus and text move with it");
    $("elsewhere").click();
    check(dialogs.contains(dialog), "and back");

    $("toggle").click();
    check(!dialogs.firstChild && !left(), "closing it leaves nothing on the page");
    $("toggle").click();
    check(dialogs.querySelector("dialog") && left() === 2, "open again");
    stop();
    check(!dialogs.firstChild && !left(), "unmounting removes what the portals drew");

    // Another app over the portal's parent leaves the dialog, until both go.
    stop = start();
    $("toggle").click();
    mount(host.firstChild, new WebAssembly.Instance(wasm).exports);
    check(dialogs.querySelector("dialog") && left() === 1, "the dialog stays while another app has the page's part");
    stop();
    check(!dialogs.firstChild && !left(), "and goes with its own app");

    // The host can be the target, and gets each event once.
    dialogs.removeAttribute("id");
    host.id = "dialogs";
    stop = start();
    $("toggle").click();
    check(host.lastChild.localName === "ui-portal-content", "the dialog is after the app in its own host");
    host.querySelector("li").click();
    check(shown() === " 2", "one click is one event: " + shown());
    stop();
    check(!host.firstChild, "nothing is left in the host");

    // Without a target the app stops, and says why.
    host.id = "nowhere-near";
    dialogs.id = "dialogs";
    stop = start();
    $("toggle").click();
    let problem = "";
    const failed = event => {
        problem = event.message;
        event.preventDefault();
    };
    addEventListener("error", failed);
    $("lost").click();
    removeEventListener("error", failed);
    check(problem.includes("no element for a portal to #nowhere"), "a lost target: " + problem);
    check(!host.firstChild && !left(), "the app has stopped");

    // From server HTML: the dialog is shown in place, then moves out as it is.
    host.innerHTML = markup;
    const served = host.firstChild;
    const field = served.querySelector("ui-portal input");
    field.value = "early";
    field.focus();
    stop = mount(served, new WebAssembly.Instance(wasm).exports,
        {hydrate, report: (_, why) => { throw new Error(why); }});
    check(dialogs.contains(field) && document.activeElement === field, "the served dialog moves, focus and all");
    check(shown().startsWith("early "), "what was typed before is in the app: " + shown());
    stop();
    outer.remove();
}
