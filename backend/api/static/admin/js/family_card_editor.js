/*
 * Product card editor (admin: Product families).
 *
 * - A version added with "Add another" starts as a copy of the one above it (size,
 *   storage, price, weight, VAT, post, active, order types); only the filling, name,
 *   text and photos are left empty.
 * - Photos picked for a version show at once as the shop's square frame.
 * - A version's header folds / unfolds it; one button folds or unfolds them all.
 */
(function () {
    "use strict";

    var COPIED = ["size", "storage", "base_price", "weight", "vat", "ships_by_post", "active", "available_for"];

    function field(row, name) {
        return row.querySelector('[name$="-' + name + '"]');
    }

    function copyDefaults(from, to) {
        COPIED.forEach(function (name) {
            var source = field(from, name);
            var target = field(to, name);
            if (!source || !target) return;
            if (source.type === "checkbox") {
                target.checked = source.checked;
            } else {
                target.value = source.value;
            }
        });
    }

    document.addEventListener("formset:added", function (event) {
        var row = event.target;
        if (!row.classList || !row.classList.contains("inline-related")) return;
        if (!row.closest("#products-group")) return;
        var rows = Array.prototype.filter.call(
            row.parentElement.children,
            function (el) {
                return el.classList.contains("inline-related") && !el.classList.contains("empty-form");
            }
        );
        var index = rows.indexOf(row);
        if (index > 0) copyDefaults(rows[index - 1], row);
    });

    // New photo previews
    function strip(input) {
        var holder = input.parentElement.querySelector(".family-photo-new");
        if (!holder) {
            holder = document.createElement("div");
            holder.className = "family-photo-new";
            input.insertAdjacentElement("afterend", holder);
        }
        return holder;
    }

    document.addEventListener("change", function (event) {
        var input = event.target;
        if (!input.matches || !input.matches("input.family-photo-input")) return;
        var holder = strip(input);
        (holder._urls || []).forEach(function (url) {
            URL.revokeObjectURL(url);
        });
        holder._urls = [];
        holder.textContent = "";
        Array.prototype.forEach.call(input.files || [], function (file) {
            var url = URL.createObjectURL(file);
            holder._urls.push(url);
            var cell = document.createElement("span");
            cell.className = "family-photo";
            var frame = document.createElement("span");
            frame.className = "family-photo__frame";
            var img = document.createElement("img");
            img.src = url;
            img.alt = "";
            frame.appendChild(img);
            cell.appendChild(frame);
            holder.appendChild(cell);
        });
    });

    // Fold / unfold
    document.addEventListener("click", function (event) {
        var head = event.target.closest && event.target.closest("#products-group .inline-related > h3");
        if (!head) return;
        // Links and the delete tick inside the header keep working.
        if (event.target.closest("a, input, label")) return;
        head.parentElement.classList.toggle("is-collapsed");
    });

    document.addEventListener("DOMContentLoaded", function () {
        var group = document.getElementById("products-group");
        if (!group) return;
        var heading = group.querySelector("h2");
        if (!heading) return;
        var button = document.createElement("button");
        button.type = "button";
        button.className = "family-collapse-all";
        var collapsed = false;
        button.textContent = "Fold all versions";
        button.addEventListener("click", function () {
            collapsed = !collapsed;
            group.querySelectorAll(".inline-related:not(.empty-form)").forEach(function (row) {
                row.classList.toggle("is-collapsed", collapsed);
            });
            button.textContent = collapsed ? "Unfold all versions" : "Fold all versions";
        });
        heading.insertAdjacentElement("afterend", button);
    });
})();
