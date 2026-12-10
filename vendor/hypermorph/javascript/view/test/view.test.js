import test from "node:test";
import assert from "node:assert/strict";
import { branchOf, markOf, resolveView, shapeOf, SHAPE_KINDS } from "../index.js";

const descriptor = {
  object_id: "shelf", name: "Shelf", qualname: "Shelf", module: "garden", description: "花架",
  schema_definitions: {
    Node: { type: "object", name: "Node", properties: { child: { anyOf: [{ $ref: "#/$defs/Node" }, { type: "null" }] } }, required: [] },
  },
  fields: [
    { name: "slots", type: "dict", update_mode: "mapping", metadata: [],
      value_schema: { type: "object", additionalProperties: { anyOf: [{ type: "string" }, { type: "null" }] } } },
    { name: "tree", type: "Node", update_mode: "replace", metadata: [], value_schema: { $ref: "#/$defs/Node" } },
  ],
  commands: [
    { name: "move", parameters: [
      { name: "to", type: "str", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "string" }, options_from: "slots" },
    ], return_type: "None", return_schema: { type: "null" } },
  ],
};

test("options follow the state each time the view is resolved", () => {
  const first = resolveView(descriptor, { version: 0, state: { slots: { a: null, b: "fern" }, tree: null }, unavailable: {} });
  const move = first.commands[0];
  assert.equal(move.kind, "choice");
  assert.deepEqual(move.parameters[0].shape, { kind: "choice", values: ["a", "b"], source: "slots", marks: [] });
  const later = resolveView(descriptor, { version: 1, state: { slots: { c: null }, tree: null }, unavailable: { move: "花架锁着" } });
  assert.deepEqual(later.commands[0].parameters[0].shape.values, ["c"]);
  assert.equal(later.commands[0].available, false);
  assert.equal(later.commands[0].unavailable, "花架锁着");
  // 解析结果不改写缓存的计划：前一份视图里的选项保持原样。
  assert.deepEqual(move.parameters[0].shape.values, ["a", "b"]);
});

test("the pieces the description cut from the docstrings arrive as written; the docstring itself is not carried", () => {
  const explained = {
    ...descriptor,
    explanation: "架上的每一格放一盆，``slots`` 记着谁在哪。",
    commands: [{
      ...descriptor.commands[0],
      description: "挪一盆。",
      docstring: "挪一盆。\n\n挪到空格里。\n\n:param to: 哪一格\n:raises SlotTaken: 那一格有花了。",
      explanation: "挪到空格里，见 :ref:`花架的格子`。",
      returns: "挪过去以后的格子。",
      raises: [{ type: "SlotTaken", description: "那一格有花了。" }, { type: null, description: "花架锁着。" }],
    }],
  };
  const view = resolveView(explained, { version: 0, state: { slots: {}, tree: null }, unavailable: {} });
  // 解释是原文：行内记号照留，怎样显示由渲染器定。
  assert.equal(view.explanation, "架上的每一格放一盆，``slots`` 记着谁在哪。");
  const [move] = view.commands;
  assert.equal(move.explanation, "挪到空格里，见 :ref:`花架的格子`。");
  assert.equal(move.returns, "挪过去以后的格子。");
  assert.deepEqual(move.raises, [{ type: "SlotTaken", description: "那一格有花了。" }, { type: null, description: "花架锁着。" }]);
  assert.equal("docstring" in move, false);
  // 说明里什么都没有的命令与对象：都是空的，不是 undefined。
  const bare = resolveView(descriptor, { version: 0, state: { slots: {}, tree: null }, unavailable: {} });
  assert.equal(bare.explanation, null);
  assert.deepEqual([bare.commands[0].explanation, bare.commands[0].returns, bare.commands[0].raises], [null, null, []]);
});

test("a parameter hands over its own schema, carrying the shared definitions it refers to", () => {
  const tree = {
    ...descriptor,
    commands: [{ name: "graft", parameters: [
      { name: "node", type: "Node", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { $ref: "#/$defs/Node" } },
      { name: "label", type: "str", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "string", maxLength: 4 } },
    ], return_type: "None", return_schema: { type: "null" } }],
  };
  const state = { version: 0, state: { slots: {}, tree: null }, unavailable: {} };
  const [node, label] = resolveView(tree, state).commands[0].parameters;
  assert.deepEqual(node.schema, { $ref: "#/$defs/Node", $defs: tree.schema_definitions });
  assert.deepEqual(label.schema, { type: "string", maxLength: 4 });
  // 同一份描述里是同一个对象：页面按它缓存编译结果。
  assert.equal(resolveView(tree, { ...state, version: 1 }).commands[0].parameters[0].schema, node.schema);
});

test("recursive definitions stop at the second visit", () => {
  const shape = shapeOf(descriptor.fields[1].value_schema, descriptor.schema_definitions);
  assert.equal(shape.kind, "record");
  assert.equal(shape.name, "Node");
  const child = shape.fields[0].shape;
  assert.equal(child.kind, "optional");
  assert.deepEqual(child.inner, { kind: "unknown", schema: { $ref: "#/$defs/Node" }, name: "Node", marks: [] });
});

test("a nullable OptionsFrom parameter keeps its optional shell around the choice", () => {
  const nullable = {
    ...descriptor,
    commands: [{ name: "move", parameters: [
      { name: "to", type: "str | None", kind: "positional_or_keyword", required: false, metadata: [], default: null,
        value_schema: { anyOf: [{ type: "string" }, { type: "null" }] }, options_from: "slots" },
    ], return_type: "None", return_schema: { type: "null" } }],
  };
  const view = resolveView(nullable, { version: 0, state: { slots: { a: null }, tree: null }, unavailable: {} });
  assert.deepEqual(view.commands[0].parameters[0].shape,
    { kind: "optional", inner: { kind: "choice", values: ["a"], source: "slots", marks: [] }, marks: [] });
});

test("the caller parameter is handed over on its own, not as a form field", () => {
  const signed = {
    ...descriptor,
    commands: [{ name: "visit", parameters: [], return_type: "None", return_schema: { type: "null" },
      caller: { name: "by", type: "str", kind: "keyword_only", required: true, metadata: [{ kind: "caller" }],
        value_schema: { type: "string", maxLength: 8 } } }],
  };
  const [visit] = resolveView(signed, { version: 0, state: { slots: {}, tree: null }, unavailable: {} }).commands;
  assert.equal(visit.kind, "action");
  assert.deepEqual(visit.parameters, []);
  assert.equal(visit.caller.required, true);
  assert.deepEqual(visit.caller.shape, { kind: "text", maxLength: 8, marks: [] });
  assert.equal(resolveView(descriptor, { version: 0, state: { slots: {}, tree: null } }).commands[0].caller, null);
});

test("required is read from the descriptor, not inferred from the default key", () => {
  // 真实的描述里两者总是一致；这里故意拧开，只为看 view 跟的是哪一个：规则只在 Python 一处得出。
  const twisted = {
    ...descriptor,
    commands: [{ name: "move", parameters: [
      { name: "to", type: "str", kind: "positional_or_keyword", required: false, metadata: [], value_schema: { type: "string" } },
      { name: "at", type: "int", kind: "positional_or_keyword", required: true, metadata: [], default: 0, value_schema: { type: "integer" } },
    ], return_type: "None", return_schema: { type: "null" } }],
  };
  const [to, at] = resolveView(twisted, { version: 0, state: { slots: {}, tree: null }, unavailable: {} }).commands[0].parameters;
  assert.deepEqual([to.required, to.hasDefault], [false, false]);
  assert.deepEqual([at.required, at.hasDefault], [true, true]);
});

test("one-sided bounds are a number, both sides a range", () => {
  assert.deepEqual(shapeOf({ type: "integer", minimum: 0 }), { kind: "number", integer: true, minimum: 0, marks: [] });
  assert.equal(shapeOf({ type: "number", exclusiveMinimum: 0, maximum: 1 }).kind, "range");
});

const cabinet = {
  object_id: "cabinet", name: "Cabinet", qualname: "Cabinet", module: "office", description: null,
  schema_definitions: {
    // 与 Python 导出的定义同形：Content 是一条记录，标记在定义上，定义带着类型的名字。
    Content: { type: "object", name: "Content", format: "content",
      properties: { sha256: { type: "string" }, size: { type: "integer" }, media_type: { type: "string" } },
      required: ["sha256", "size", "media_type"] },
  },
  fields: [
    { name: "drawer", type: "dict", update_mode: "mapping", metadata: [],
      value_schema: { type: "object", additionalProperties: { $ref: "#/$defs/Content" } } },
    { name: "cover", type: "Content | None", update_mode: "replace", metadata: [],
      value_schema: { anyOf: [{ $ref: "#/$defs/Content" }, { type: "null" }] } },
  ],
  commands: [
    { name: "file", parameters: [
      { name: "label", type: "str", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "string" } },
      { name: "content", type: "Content", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { $ref: "#/$defs/Content" } },
    ], return_type: "None", return_schema: { type: "null" } },
    { name: "set_cover", modifies: ["cover"], parameters: [
      { name: "cover", type: "Content | None", kind: "positional_or_keyword", required: true, metadata: [],
        value_schema: { anyOf: [{ $ref: "#/$defs/Content" }, { type: "null" }] } },
    ], return_type: "None", return_schema: { type: "null" } },
  ],
};

test("a mapping carries what was said about its keys", () => {
  // 键总是文字；起了名字的键类型带着名字与标题，内联写在键上的话同样带到，没说时就是光秃秃的文字。
  const definitions = { TaskId: { type: "string", name: "TaskId", title: "编号" } };
  const named = shapeOf({ type: "object", additionalProperties: { type: "string" }, propertyNames: { $ref: "#/$defs/TaskId" } }, definitions);
  assert.deepEqual(named.keys, { kind: "text", name: "TaskId", title: "编号", marks: [] });
  const inline = shapeOf({ type: "object", additionalProperties: { type: "string" }, propertyNames: { title: "编号", description: "点分十进制" } });
  assert.deepEqual(inline.keys, { kind: "text", title: "编号", description: "点分十进制", marks: [] });
  assert.deepEqual(shapeOf({ type: "object", additionalProperties: { type: "string" } }).keys, { kind: "text", marks: [] });
});

test("a Content reference is a file, wherever it sits", () => {
  const view = resolveView(cabinet, { version: 0, state: { drawer: {}, cover: null } });
  const [drawer, cover] = view.fields;
  const file = { kind: "file", name: "Content", marks: [] };
  assert.deepEqual(drawer.shape, { kind: "mapping", keys: { kind: "text", marks: [] }, values: file, marks: [] });
  assert.deepEqual(cover.shape, { kind: "optional", inner: file, name: "Content", marks: [] });
  const [upload, setCover] = view.commands;
  assert.deepEqual(upload.parameters.map((parameter) => parameter.shape), [{ kind: "text", marks: [] }, file]);
  // 参数的原样 schema 照旧带着 $defs：页面检查交回的 Content 合不合格。
  assert.equal(upload.parameters[1].schema.$defs, cabinet.schema_definitions);
  // 同形的设值器照常认出：换封面的表单从当前的封面改起。
  assert.equal(setCover.sets, "cover");
  // 标记只在 Content 上：别的记录仍是 record。
  assert.equal(shapeOf({ type: "object", properties: { size: { type: "integer" } } }).kind, "record");
});

const panel = {
  object_id: "pot", name: "Pot", qualname: "Pot", module: "garden", description: null,
  schema_definitions: {},
  fields: [
    { name: "lamp", type: "bool", update_mode: "replace", metadata: [], value_schema: { type: "boolean" } },
    { name: "journal", type: "str", update_mode: "append", metadata: [], value_schema: { type: "string" } },
    { name: "spots", type: "list", update_mode: "replace", metadata: [], value_schema: { type: "array", items: { type: "string" } } },
    { name: "spot", type: "str", update_mode: "replace", metadata: [], value_schema: { type: "string" } },
  ],
  commands: [
    { name: "switch", modifies: ["lamp"], parameters: [
      { name: "on", type: "bool", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "boolean" } },
    ], return_type: "None", return_schema: { type: "null" } },
    { name: "off", modifies: ["lamp"], parameters: [], return_type: "None", return_schema: { type: "null" } },
    { name: "note", modifies: ["journal"], parameters: [
      { name: "text", type: "str", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "string" } },
    ], return_type: "None", return_schema: { type: "null" } },
    { name: "pick", modifies: ["spot"], parameters: [
      { name: "to", type: "str", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "string" }, options_from: "spots" },
    ], return_type: "None", return_schema: { type: "null" } },
    { name: "both", modifies: ["lamp", "spot"], parameters: [
      { name: "on", type: "bool", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "boolean" } },
    ], return_type: "None", return_schema: { type: "null" } },
    { name: "look", parameters: [], return_type: "None", return_schema: { type: "null" } },
  ],
};

test("a setter changes one field and takes one value of that field's shape", () => {
  const view = resolveView(panel, { version: 0, state: { lamp: false, journal: "", spots: ["a"], spot: "a" } });
  const sets = Object.fromEntries(view.commands.map((command) => [command.name, command.sets]));
  // 追加日志的形状是 log、参数是 text；OptionsFrom 的取值来自另一个字段；改两个字段的不是设值器。
  assert.deepEqual(sets, { switch: "lamp", off: null, note: null, pick: null, both: null, look: null });
  const fields = Object.fromEntries(view.fields.map((field) => [field.name, [field.setter, field.modifiedBy]]));
  assert.deepEqual(fields, {
    lamp: ["switch", ["switch", "off", "both"]],
    journal: [null, ["note"]],
    spots: [null, []],
    spot: [null, ["pick", "both"]],
  });
  assert.equal(view.commands.find((command) => command.name === "look").modifies, null);
});

test("fields carry their lifecycle as the descriptor declares it", () => {
  const kept = {
    ...panel,
    fields: [
      { name: "piece", type: "str", update_mode: "replace", metadata: [], value_schema: { type: "string" },
        kept: { survives: "process", may_lose: 2.0 } },
      { name: "readings", type: "list", update_mode: "append", metadata: [], value_schema: { type: "array", items: { type: "integer" } },
        kept: { survives: "process", may_lose: 0 }, resident: { last: 100 } },
      // 旧服务端的描述没有这两项；新的没声明时写 null。
      { name: "visits", type: "str", update_mode: "replace", metadata: [], value_schema: { type: "string" } },
      { name: "draft", type: "str", update_mode: "replace", metadata: [], value_schema: { type: "string" }, kept: null, resident: null },
    ],
    commands: [],
  };
  const view = resolveView(kept, { version: 0, state: { piece: "月光", readings: [1], visits: "", draft: "" } });
  const lifecycle = Object.fromEntries(view.fields.map((field) => [field.name, [field.kept, field.resident]]));
  assert.deepEqual(lifecycle, {
    piece: [{ survives: "process", mayLose: 2 }, null],
    readings: [{ survives: "process", mayLose: 0 }, { last: 100 }],
    visits: [null, null],
    draft: [null, null],
  });
});


// 与 Python 的 declared_layers 同一组情形（tests/clients/test_help.py 的别名单位与外层覆盖、tests/clients/test_view.py 的跨语言比对）。
const celsius = { Celsius: { type: "number", name: "Celsius", title: "温度", marks: [{ mark: "Unit", unit: "°C" }] } };

test("declarations merge from the outside in: the alias says °C, the field outside says K", () => {
  assert.deepEqual(shapeOf({ $ref: "#/$defs/Celsius" }, celsius),
    { kind: "number", integer: false, name: "Celsius", title: "温度", marks: [{ mark: "Unit", unit: "°C" }] });
  const outer = shapeOf({ $ref: "#/$defs/Celsius", title: "气温", marks: [{ mark: "Unit", unit: "K" }, { mark: "Tag", word: "a" }] }, celsius);
  assert.equal(outer.title, "气温");
  assert.equal(outer.name, "Celsius");
  assert.deepEqual(outer.marks, [{ mark: "Unit", unit: "K" }, { mark: "Tag", word: "a" }]);
  assert.deepEqual(markOf(outer, "Unit"), { unit: "K" });
  assert.equal(markOf(outer, "Language"), undefined);
});

test("several marks of one name in one layer all stay, in declared order", () => {
  const shape = shapeOf({ type: "string", marks: [{ mark: "Tag", word: "a" }, { mark: "Tag", word: "b" }] });
  assert.deepEqual(shape.marks, [{ mark: "Tag", word: "a" }, { mark: "Tag", word: "b" }]);
});

test("a nullable value carries what was said on the shell and on the value, and so does its inner shape", () => {
  // Annotated[float | None, Title(…)]：标题在外壳上；Unit 是标记，Python 把它落在取值那一支。
  const whole = shapeOf({ anyOf: [{ type: "number", marks: [{ mark: "Unit", unit: "°C" }] }, { type: "null" }], title: "气温" });
  // Annotated[float, Title(…), Unit(…)] | None：都在取值那一支。
  const inner = shapeOf({ anyOf: [{ type: "number", title: "气温", marks: [{ mark: "Unit", unit: "°C" }] }, { type: "null" }] });
  const expected = { kind: "number", integer: false, title: "气温", marks: [{ mark: "Unit", unit: "°C" }] };
  for (const shape of [whole, inner]) {
    assert.equal(shape.kind, "optional");
    assert.equal(shape.title, "气温");
    assert.deepEqual(shape.marks, expected.marks);
    assert.deepEqual(shape.inner, expected);
  }
});

test("a title beside a reference covers the definition's own words; the record keeps its fields' titles", () => {
  const definitions = { Task: { type: "object", name: "Task", description: "一项", properties: { why: { type: "string", title: "为什么" } }, required: [] } };
  const shape = shapeOf({ $ref: "#/$defs/Task", title: "条目" }, definitions);
  assert.equal(shape.kind, "record");
  assert.deepEqual([shape.name, shape.title, shape.description], ["Task", "条目", "一项"]);
  assert.equal(shape.fields[0].shape.title, "为什么");
  // 类型的名字只来自定义的 name，不来自 $defs 的键。
  assert.equal(shapeOf({ $ref: "#/$defs/desk_a__Task" }, { desk_a__Task: { ...definitions.Task } }).name, "Task");
});

test("time, date, duration and links have their own shape words", () => {
  const kinds = ["date-time", "date", "duration", "uri", "uri-reference"].map((format) => shapeOf({ type: "string", format }).kind);
  assert.deepEqual(kinds, ["time", "date", "duration", "link", "link"]);
  assert.equal(shapeOf({ type: "string", format: "multiline" }).kind, "text");
  assert.ok(["time", "date", "duration", "link"].every((kind) => SHAPE_KINDS.includes(kind)));
});

// loommux 一格的输出（2026-12-02 照 describe_type(Kernel) 取的原样）：字与图按先后，字是带文法的追加文字，图是一条记录。
const output = {
  Output: {
    type: "array", name: "Output", updateMode: "append",
    items: { anyOf: [{ type: "string", updateMode: "append", marks: [{ mark: "Language", name: "ansi" }] }, { $ref: "#/$defs/Display" }] },
  },
  Display: { type: "object", name: "Display", properties: { data: { type: "object", additionalProperties: true } }, required: ["data"] },
};

test("a union of shapes is a union, and each value is drawn by the one branch that holds it", () => {
  const shape = shapeOf({ $ref: "#/$defs/Output" }, output);
  assert.equal(shape.kind, "collection");
  const union = shape.items;
  assert.equal(union.kind, "union");
  assert.deepEqual(union.options.map((option) => option.kind), ["log", "record"]);
  const text = branchOf(union, "\u001b[32mok\u001b[0m\n");
  assert.equal(text.kind, "log");
  assert.deepEqual(markOf(text, "Language"), { name: "ansi" });
  const image = branchOf(union, { data: { "image/png": "iVBOR", "text/plain": "<Figure>" } });
  assert.deepEqual([image.kind, image.name], ["record", "Display"]);
  assert.ok(SHAPE_KINDS.includes("union"));
});

test("a union that can also be null is an optional around the union, not an optional of one of its types", () => {
  const shape = shapeOf({ anyOf: [{ type: "string" }, { type: "integer" }, { type: "null" }] });
  assert.equal(shape.kind, "optional");
  assert.deepEqual(shape.inner.options.map((option) => option.kind), ["text", "number"]);
});

test("when several branches hold a value, the discriminating field decides; otherwise the value stays unknown", () => {
  const record = (kind, extra) => ({ type: "object", properties: { kind: { const: kind }, ...extra }, required: ["kind"] });
  const tagged = shapeOf({ oneOf: [record("cat", { lives: { type: "integer" } }), record("dog", {})], discriminator: { propertyName: "kind" } });
  assert.equal(tagged.discriminator, "kind");
  assert.equal(branchOf(tagged, { kind: "dog" }).fields[0].shape.values[0], "dog");
  // 没有写下判别键时，各支上只有一个取值的字段也认得出。
  const untagged = shapeOf({ anyOf: [record("cat", {}), record("dog", {})] });
  assert.equal(branchOf(untagged, { kind: "cat" }).fields[0].shape.values[0], "cat");
  // 两种记录都装得下、又没有什么分得开它们：不替值挑，交回 unknown。
  const plain = shapeOf({ anyOf: [{ type: "object", properties: { a: { type: "string" } } }, { type: "object", properties: { b: { type: "string" } } }] });
  assert.equal(branchOf(plain, { a: "x" }).kind, "unknown");
  // 哪一支都装不下也是 unknown。
  assert.equal(branchOf(shapeOf({ anyOf: [{ type: "string" }, { type: "integer" }] }), true).kind, "unknown");
});

test("a log keeps the declarations of its text, and fields and parameters carry the title", () => {
  const worded = {
    ...panel,
    fields: [
      { name: "output", type: "str", update_mode: "append", metadata: [], description: "它说的",
        value_schema: { type: "string", title: "说过的话", description: "它说的", marks: [{ mark: "Language", name: "markdown" }] } },
      { name: "lamp", type: "bool", update_mode: "replace", metadata: [], value_schema: { type: "boolean", title: "灯" } },
    ],
    commands: [
      // 字段写了标题，参数没写：形状的结构相同，它仍是 lamp 的设值器。
      { name: "switch", modifies: ["lamp"], parameters: [
        { name: "on", type: "bool", kind: "positional_or_keyword", required: true, metadata: [], value_schema: { type: "boolean" } },
      ], return_type: "None", return_schema: { type: "null" } },
    ],
  };
  const view = resolveView(worded, { version: 0, state: { output: "", lamp: false } });
  const [output, lamp] = view.fields;
  assert.deepEqual(output.shape, { kind: "log", title: "说过的话", description: "它说的", marks: [{ mark: "Language", name: "markdown" }] });
  assert.equal(output.title, "说过的话");
  assert.equal(output.description, output.shape.description);
  assert.equal(lamp.setter, "switch");
  assert.equal(view.commands[0].parameters[0].title, null);
});

test("text declared append inside a record or a mapping is a log, like a top-level append field", () => {
  const definitions = {
    Flight: {
      type: "object",
      properties: {
        output: { type: "string", updateMode: "append", marks: [{ mark: "Language", name: "ansi" }] },
        log: { type: "array", items: { type: "string" }, updateMode: "append" },
        phase: { type: "string" },
        started: { type: "string", format: "date-time", updateMode: "append" },
      },
      required: ["output", "log", "phase", "started"],
    },
  };
  const flights = shapeOf({ type: "object", additionalProperties: { $ref: "#/$defs/Flight" } }, definitions);
  const members = Object.fromEntries(flights.values.fields.map((member) => [member.name, member.shape]));
  assert.deepEqual(members.output, { kind: "log", marks: [{ mark: "Language", name: "ansi" }] });
  // 列表照旧是集合；格式说了是时刻的文字仍是时刻，与顶层只把 text 改成 log 同一个次序。
  assert.equal(members.log.kind, "collection");
  assert.equal(members.phase.kind, "text");
  assert.equal(members.started.kind, "time");
});
