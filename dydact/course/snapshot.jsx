// ES3-compatible, read-only. Only local variables are assigned.
(function () {
    function encode(v) {
        if (v === null || v === undefined) return "null";
        if (typeof v === "string") return '"' + v.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\r/g, "\\r").replace(/\n/g, "\\n").replace(/\t/g, "\\t") + '"';
        if (typeof v === "number") return isFinite(v) ? String(v) : "null";
        if (typeof v === "boolean") return String(v);
        var parts = [], key;
        if (v instanceof Array) {
            for (key = 0; key < v.length; key++) parts.push(encode(v[key]));
            return "[" + parts.join(",") + "]";
        }
        for (key in v) if (v.hasOwnProperty(key)) parts.push(encode(key) + ":" + encode(v[key]));
        return "{" + parts.join(",") + "}";
    }
    function color(c) {
        switch (c.typename) {
            case "RGBColor": return "rgb:" + [c.red, c.green, c.blue].join(",");
            case "CMYKColor": return "cmyk:" + [c.cyan, c.magenta, c.yellow, c.black].join(",");
            case "GrayColor": return "gray:" + c.gray;
            case "SpotColor": return "spot:" + c.spot.name + ":" + c.tint;
            case "GradientColor": return "gradient:" + c.gradient.name;
            case "PatternColor": return "pattern:" + c.pattern.name;
        }
        return "";
    }
    function documentKey(doc) {
        try { if (doc.fullName.exists) return doc.fullName.fsName; } catch (e) {}
        return doc.name;
    }
    var out = {document_count: app.documents.length, document: null, documents: [], paths: []};
    for (var di = 0; di < app.documents.length; di++) out.documents.push(documentKey(app.documents[di]));
    if (!app.documents.length) return encode(out);
    var d = app.activeDocument, v = d.activeView, items = d.pathItems;
    out.document = d.name;
    out.saved = d.saved;
    out.path = "";
    out.file_exists = false;
    try { out.path = d.fullName.fsName; out.file_exists = d.fullName.exists; } catch (e) {}
    out.document = out.file_exists ? out.path : d.name;
    out.artboard = d.artboards[d.artboards.getActiveArtboardIndex()].artboardRect;
    out.view = {zoom: v.zoom, center: v.centerPoint, bounds: v.bounds};
    out.truncated = items.length > 200;
    for (var i = 0; i < Math.min(items.length, 200); i++) {
        var p = items[i];
        if (p.guides || p.clipping || p.hidden || p.locked) continue;
        var b = p.geometricBounds, rectangle = p.closed && p.pathPoints.length === 4;
        for (var j = 0; rectangle && j < 4; j++) {
            var point = p.pathPoints[j], a = point.anchor;
            rectangle = Math.min(Math.abs(a[0]-b[0]), Math.abs(a[0]-b[2])) < .5
                && Math.min(Math.abs(a[1]-b[1]), Math.abs(a[1]-b[3])) < .5
                && Math.abs(point.leftDirection[0]-a[0]) < .01 && Math.abs(point.leftDirection[1]-a[1]) < .01
                && Math.abs(point.rightDirection[0]-a[0]) < .01 && Math.abs(point.rightDirection[1]-a[1]) < .01;
        }
        rectangle = rectangle && Math.abs(b[2]-b[0]) > 1 && Math.abs(b[1]-b[3]) > 1;
        var id = "";
        try { id = p.uuid; } catch (e2) {}
        if (!id) throw new Error("This Illustrator version does not expose artwork UUIDs.");
        out.paths.push({id: id, rectangle: rectangle, bounds: b, selected: p.selected,
                        fill: p.filled ? color(p.fillColor) : ""});
    }
    return encode(out);
})();
