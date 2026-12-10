/**
 * 无头界面解析：从对象描述与当前 Snapshot 推出“这里需要什么控件”，不渲染任何东西。
 *
 * 渲染分两层（docs/explanation/ui-projection.rst 的“渲染分两层”）。从描述推出
 * 展示形状与操作形状不依赖任何界面框架，属于 SDK；从形状推出具体组件与外观
 * 属于应用，由应用拥有的组件登记表承担。浏览器、终端与测试读取同一份视图模型。
 *
 * 形状只从 JSON Schema 与描述里的领域事实推出，不猜测外观：有上下界的整数是
 * range，不是“滑块”；渲染成滑块、仪表还是进度条由组件登记表决定。
 *
 * 命令与字段的关系也在这里推出：命令陈述了 ``modifies``，字段就知道哪些命令改动
 * 它；满足设值器条件的命令由这里认出，渲染器不必各自再猜一遍。
 *
 * 每一层形状还带着声明处说过的话（docs/explanation/matching/view.rst）：类型的名字、标题、解释、例子与
 * 标记。它们原样从 schema 取，不猜、不挑：没说的就没有，用哪个件画是应用那张表的事。
 */

const plans = new WeakMap();

// Content 的 schema 带着这个标记（Python 一侧的 hypermorph.content.values.CONTENT_FORMAT）：引用照它认，不猜键名。
const CONTENT_FORMAT = "content";

/**
 * 形状词：无头层对值的结构的全部称呼，封闭的一小组，由 SDK 定（matching 的“结构里的类型各有形状词”）。
 * 应用的类型名与标记名是同一张表里的键，不能与它们相同；``build.mjs`` 把这份清单写成 ``kinds.json``\ ，
 * Python 描述类时照它拒绝撞名，清单只写在这里。
 */
export const SHAPE_KINDS = Object.freeze([
  "toggle", "choice", "range", "number", "text", "log", "file", "time", "date", "duration", "link",
  "collection", "tuple", "mapping", "record", "optional", "union", "unknown",
]);

// 结构里的类型各有形状词：pydantic 给 datetime、date、timedelta 与 URL 类型写下的 format。
// uri 与 uri-reference 都是 link：值是一个地址，是声明处说的；绝对还是相对，是值自己的事（docs/explanation/matching/spec.rst）。
const FORMAT_KINDS = { "date-time": "time", date: "date", duration: "duration", uri: "link", "uri-reference": "link" };

// 声明处给人读的话在 schema 里的键；类型的名字另在定义的 name 上，标记在 marks 里。
const WORDS = ["name", "title", "description", "examples"];

/**
 * 解析对象的视图模型。描述在对象打开期间不变，静态部分按描述缓存，每次只绑定
 * 当前状态、可选值与不可用原因。
 */
export function resolveView(descriptor, snapshot) {
  let plan = plans.get(descriptor);
  if (plan === undefined) {
    plan = planOf(descriptor);
    plans.set(descriptor, plan);
  }
  const state = snapshot.state;
  const unavailable = snapshot.unavailable ?? {};
  return {
    objectId: descriptor.object_id,
    name: descriptor.name,
    description: descriptor.description ?? null,
    explanation: descriptor.explanation ?? null,
    version: snapshot.version,
    fields: plan.fields.map((field) => ({ ...field, value: state[field.name] })),
    commands: plan.commands.map((command) => bindCommand(command, state, unavailable)),
  };
}

function planOf(descriptor) {
  const definitions = descriptor.schema_definitions ?? {};
  const fields = descriptor.fields.map((field) => {
    let shape = shapeOf(field.value_schema, definitions);
    // 追加是字段的变化形状，不是值的类型：同一个 str 字段可以是标题，也可以是日志。
    if (field.update_mode === "append" && shape.kind === "text") shape = { ...declaredOf(shape), kind: "log" };
    return {
      name: field.name,
      title: shape.title ?? null,
      description: field.description ?? null,
      updateMode: field.update_mode,
      shape,
      // 生命周期照描述交付，句子由渲染器自己说（ui-projection 的“渲染分两层”）。
      kept: field.kept ? { survives: field.kept.survives, mayLose: field.kept.may_lose } : null,
      resident: field.resident ? { last: field.resident.last } : null,
    };
  });
  const commands = descriptor.commands.map((command) => ({
    name: command.name,
    description: command.description ?? null,
    // 说明切开以后的几段都是原文，行内记号照留（design-direction 的“说明有结构：切一次，原样交出”）；怎样显示由渲染器定。
    explanation: command.explanation ?? null,
    returns: command.returns ?? null,
    raises: (command.raises ?? []).map((raised) => ({ type: raised.type ?? null, description: raised.description })),
    irreversible: command.irreversible ?? false,
    modifies: command.modifies ?? null,
    result: shapeOf(command.return_schema, definitions),
    parameters: command.parameters.map((parameter) => parameterOf(parameter, definitions)),
    // 调用者由连接声明、Runtime 填入，表单不画它；它的形状留给问人名字的那一处（登录）。
    caller: command.caller ? parameterOf(command.caller, definitions) : null,
  }));
  for (const command of commands) command.sets = setterTarget(command, fields);
  for (const field of fields) {
    field.modifiedBy = commands
      .filter((command) => command.modifies?.includes(field.name))
      .map((command) => command.name);
    field.setter = commands.find((command) => command.sets === field.name)?.name ?? null;
  }
  return { fields, commands };
}

function parameterOf(parameter, definitions) {
  const shape = shapeOf(parameter.value_schema, definitions);
  return {
    name: parameter.name,
    title: shape.title ?? null,
    description: parameter.description ?? null,
    kind: parameter.kind,
    variadic: parameter.kind === "var_positional" || parameter.kind === "var_keyword",
    // 必不必填的规则只在 Python 一处得出，描述带着结果（ui-projection 的裸 HTTP 一节）。
    required: parameter.required,
    hasDefault: "default" in parameter,
    // 只在有默认值时带 default 键，与线上描述一样：null 默认值与没有默认值靠键是否存在区分。
    ...("default" in parameter ? { default: parameter.default } : {}),
    optionsFrom: parameter.options_from ?? null,
    shape,
    schema: ownSchema(parameter.value_schema, definitions),
  };
}

/**
 * 参数的原样 schema，引用了共享定义时把 ``$defs`` 带在身上：页面按参数各自编译、检查它
 * （ui-projection 的“表单：提交之前说出值哪里不对”），一份拿出去就能用，不必再回头找描述。
 * 同一份描述里它是同一个对象，检查方可以按它缓存编译结果。
 */
function ownSchema(schema, definitions) {
  if (schema === undefined || schema === null) return null;
  return JSON.stringify(schema).includes('"$ref"') ? { ...schema, $defs: definitions } : schema;
}

/**
 * 设值器：只改一个字段、只收一个值，而这个值与字段是同一种形状——``set_mode(mode)``
 * 之于 ``mode``，``switch_lamp(on)`` 之于 ``lamp``。``OptionsFrom`` 参数的取值来自
 * 另一个字段，追加字段的形状是 log 而参数是 text，这两种都不是设值器。
 *
 * “同一种形状”比的是结构：字段写了标题、单位而参数没写，它仍是这个字段的设值器。
 */
function setterTarget(command, fields) {
  if (command.modifies === null || command.modifies.length !== 1) return null;
  if (command.parameters.length !== 1) return null;
  const [only] = command.parameters;
  if (only.variadic || only.optionsFrom !== null) return null;
  const field = fields.find((candidate) => candidate.name === command.modifies[0]);
  // 两边的形状由同一个 shapeOf 构造，键序确定，去掉声明的话以后序列化比较就是结构比较。
  return field !== undefined && JSON.stringify(structureOf(field.shape)) === JSON.stringify(structureOf(only.shape))
    ? field.name
    : null;
}

function structureOf(value) {
  if (Array.isArray(value)) return value.map(structureOf);
  if (value === null || typeof value !== "object") return value;
  // 只有形状（带 kind 的那一层）上的 name 是类型的名字；记录字段条目里的 name 是字段名，属于结构。
  const shape = "kind" in value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key]) => !shape || (key !== "marks" && !WORDS.includes(key)))
      .map(([key, item]) => [key, structureOf(item)]),
  );
}

function bindCommand(command, state, unavailable) {
  const parameters = command.parameters.map((parameter) => {
    if (parameter.optionsFrom === null) return parameter;
    // 可选值随状态变化：每次绑定都从当前状态取，界面中的选项与 Runtime 执行时
    // 检查的集合来自同一个字段。
    const declared = parameter.shape.kind === "optional" ? parameter.shape.inner : parameter.shape;
    const choice = { ...declaredOf(declared), kind: "choice", values: optionsOf(state[parameter.optionsFrom]), source: parameter.optionsFrom };
    // 可空参数的 None 表示不选，Runtime 不拿它比较集合；外壳留着，渲染器才知道可以不选。
    const shape = parameter.shape.kind === "optional" ? { ...declaredOf(parameter.shape), kind: "optional", inner: choice } : choice;
    return { ...parameter, shape };
  });
  const reason = Object.hasOwn(unavailable, command.name) ? unavailable[command.name] : null;
  return {
    ...command,
    parameters,
    kind: operationKind(parameters),
    available: reason === null,
    unavailable: reason,
  };
}

function optionsOf(source) {
  if (Array.isArray(source)) return [...source];
  if (source !== null && typeof source === "object") return Object.keys(source);
  return [];
}

function operationKind(parameters) {
  if (parameters.length === 0) return "action";
  const [only] = parameters;
  if (parameters.length === 1 && !only.variadic && only.shape.kind === "choice") return "choice";
  return "form";
}

/**
 * 把一份 JSON Schema 归为展示形状。``$ref`` 指向描述里的共享定义；递归定义在
 * 第二次进入同一定义时停下，成为 unknown，渲染器可以按原始 JSON 显示它。
 *
 * 类型的名字取定义里的 ``name``（Python 一侧生成 schema 时写下的 ``__name__``），不取 ``$defs`` 的键：
 * pydantic 会把键改写成 ``desk_a__Task``、``Box_int_``。
 *
 * 每一层形状都带着声明处说过的话（``name``、``title``、``description``、``examples`` 与 ``marks``\ ，``marks``
 * 没有时是空数组）。一句话可以写在 ``$ref`` 旁、可空外壳上、取值上或别名的定义里，读者要得到同一个结果，所以
 * 由外向里合并：这一层 → 可空的取值 → 引用的定义，外面一层写了就是它，同名的标记外层盖过内层，同一层里同名的
 * 照声明的顺序都留下。次序与 Python 一侧的 ``declared_layers`` 相同（objects/public_values.py），help 与页面读到
 * 同一句。可空外壳上的话也合并进 ``inner``\ ：画取值的件拿到的就是全的。
 *
 * 一份 ``Content``（字节的引用）是 file：它是一条有三个键的记录，可读者要的是“这里是一个文件”——参数选文件上传，
 * 字段按类型显示。
 */
export function shapeOf(schema, definitions = {}, visiting = new Set()) {
  if (schema === undefined || schema === null) return { kind: "unknown", schema: null, marks: [] };
  return declared(schema, structure(schema, definitions, visiting));
}

/** 从一个形状上取一个标记带的话（不含 ``mark`` 键）；没有这个标记时为 ``undefined``\ 。 */
export function markOf(shape, name) {
  const found = shape.marks.find((mark) => mark.mark === name);
  if (found === undefined) return undefined;
  const { mark: _, ...fields } = found;
  return fields;
}

function structure(schema, definitions, visiting) {
  if (typeof schema.$ref === "string") {
    const key = schema.$ref.split("/").pop();
    const target = definitions[key];
    if (target === undefined || visiting.has(key)) {
      return { kind: "unknown", schema, ...(typeof target?.name === "string" ? { name: target.name } : {}), marks: [] };
    }
    return shapeOf(target, definitions, new Set([...visiting, key]));
  }
  if (schema.format === CONTENT_FORMAT) return { kind: "file", marks: [] };
  const nullable = nullableInner(schema);
  if (nullable !== null) {
    const inner = declared(schema, shapeOf(nullable, definitions, visiting));
    return { ...declaredOf(inner), kind: "optional", inner };
  }
  const union = unionOf(schema, definitions, visiting);
  if (union !== null) return union;
  if (Array.isArray(schema.enum)) return { kind: "choice", values: [...schema.enum], source: null, marks: [] };
  if ("const" in schema) return { kind: "choice", values: [schema.const], source: null, marks: [] };
  switch (schema.type) {
    case "boolean":
      return { kind: "toggle", marks: [] };
    case "integer":
    case "number":
      return numberShape(schema);
    case "string":
      if (Object.hasOwn(FORMAT_KINDS, schema.format)) return { kind: FORMAT_KINDS[schema.format], marks: [] };
      // 值里面那一层声明的追加写在 schema 上（字段一级的在描述的 update_mode，见 planOf）：与顶层一样，追加的文字是日志。
      if (schema.updateMode === "append") return { kind: "log", marks: [] };
      return pick({ kind: "text", marks: [] }, schema, ["minLength", "maxLength", "pattern", "format"]);
    case "array":
      if (Array.isArray(schema.prefixItems)) {
        return { kind: "tuple", items: schema.prefixItems.map((item) => shapeOf(item, definitions, visiting)), marks: [] };
      }
      return { kind: "collection", items: shapeOf(schema.items, definitions, visiting), marks: [] };
    case "object":
      if (schema.properties !== undefined) return recordShape(schema, definitions, visiting);
      if (schema.additionalProperties !== undefined && typeof schema.additionalProperties === "object") {
        // JSON 对象的键总是字符串：键上说过的话（propertyNames 的标题、解释、名字与标记）带在一个文字形状上，键也是值。
        // 没说时它就是光秃秃的文字，读者照旧写中性的“键”。
        const keys = shapeOf({ type: "string", ...(schema.propertyNames ?? {}) }, definitions, visiting);
        return { kind: "mapping", keys, values: shapeOf(schema.additionalProperties, definitions, visiting), marks: [] };
      }
      return { kind: "unknown", schema, marks: [] };
    default:
      return { kind: "unknown", schema, marks: [] };
  }
}

/** 这一层自己写下的话盖过里面的：标题、解释、例子与名字外层优先；标记外层的在前，同名的内层让位。 */
function declared(schema, shape) {
  const words = Object.fromEntries(WORDS.filter((key) => wordOf(schema, key) !== undefined).map((key) => [key, schema[key]]));
  const own = Array.isArray(schema.marks) ? schema.marks : [];
  const covered = new Set(own.map((mark) => mark.mark));
  return { ...shape, ...words, marks: [...own, ...shape.marks.filter((mark) => !covered.has(mark.mark))] };
}

function wordOf(schema, key) {
  const value = schema[key];
  if (key === "examples") return Array.isArray(value) ? value : undefined;
  return typeof value === "string" ? value : undefined;
}

function declaredOf(shape) {
  const words = Object.fromEntries(WORDS.filter((key) => shape[key] !== undefined).map((key) => [key, shape[key]]));
  return { ...words, marks: shape.marks };
}

function nullableInner(schema) {
  if (!Array.isArray(schema.anyOf) || schema.anyOf.length !== 2) return null;
  const others = schema.anyOf.filter((option) => option.type !== "null");
  return others.length === 1 ? others[0] : null;
}

/**
 * 几种形状的并集（``anyOf`` 或 ``oneOf`` 里不止一种非空的取值）：``union``，``options`` 是每一支的形状；还能是 ``null``
 * 时外面包一层 ``optional``，与只有一种取值的可空值同一个样子。pydantic 写下的 ``discriminator`` 带着它的键名。
 */
function unionOf(schema, definitions, visiting) {
  const branches = Array.isArray(schema.anyOf) ? schema.anyOf : Array.isArray(schema.oneOf) ? schema.oneOf : null;
  if (branches === null) return null;
  const present = branches.filter((option) => option.type !== "null");
  if (present.length < 2) return null;
  const key = schema.discriminator?.propertyName;
  const union = {
    kind: "union",
    options: present.map((option) => shapeOf(option, definitions, visiting)),
    ...(typeof key === "string" ? { discriminator: key } : {}),
    marks: [],
  };
  if (present.length === branches.length) return union;
  const inner = declared(schema, union);
  return { ...declaredOf(inner), kind: "optional", inner };
}

/**
 * 一个值属于并集的哪一支（docs/explanation/matching/spec.rst 的“几种形状的并集”）：只看值线上的类型与每一支装不装得下它，
 * 恰好一支装得下就是它；几支都装得下时，看记录上的判别键（``discriminator``，或各支取值唯一的字段）；还分不出来就交回
 * ``unknown``。不按声明的先后挑：两支都装得下时，先后是写的人顺手排的，不是这个值的事实。
 */
export function branchOf(shape, value) {
  const fitting = shape.options.filter((option) => fits(option, value));
  if (fitting.length === 1) return fitting[0];
  const claimed = fitting.filter((option) => claims(option, value, shape.discriminator));
  if (claimed.length === 1) return claimed[0];
  return { kind: "unknown", schema: null, marks: [] };
}

function fits(shape, value) {
  switch (shape.kind) {
    case "optional":
      return value === null || fits(shape.inner, value);
    case "union":
      return shape.options.some((option) => fits(option, value));
    case "toggle":
      return typeof value === "boolean";
    case "choice":
      return shape.source !== null || shape.values.some((option) => JSON.stringify(option) === JSON.stringify(value));
    case "range":
    case "number":
      return typeof value === "number" && (!shape.integer || Number.isInteger(value));
    case "text":
    case "log":
    case "time":
    case "date":
    case "duration":
    case "link":
      return typeof value === "string";
    case "collection":
    case "tuple":
      return Array.isArray(value);
    case "file":
    case "mapping":
    case "record":
      return typeof value === "object" && value !== null && !Array.isArray(value);
    default:
      return true;
  }
}

/** 记录在判别键上认领这个值：键上只有一个取值，值在这个键上写的就是它。没给键名时看记录里每个只有一个取值的字段。 */
function claims(shape, value, key) {
  if (shape.kind !== "record") return false;
  const fixed = shape.fields.filter(({ name, shape: field }) => (key === undefined || name === key) && field.kind === "choice" && field.values.length === 1);
  return fixed.length > 0 && fixed.every(({ name, shape: field }) => JSON.stringify(value[name]) === JSON.stringify(field.values[0]));
}

function numberShape(schema) {
  const shape = pick({ integer: schema.type === "integer" }, schema, [
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
  ]);
  // 两端都有界时，值在一段确定的区间里：这是领域事实，进度条或仪表由组件决定。
  const lower = shape.minimum ?? shape.exclusiveMinimum;
  const upper = shape.maximum ?? shape.exclusiveMaximum;
  return { kind: lower !== undefined && upper !== undefined ? "range" : "number", ...shape, marks: [] };
}

function recordShape(schema, definitions, visiting) {
  const required = new Set(schema.required ?? []);
  return {
    kind: "record",
    fields: Object.entries(schema.properties).map(([name, child]) => ({
      name,
      required: required.has(name),
      shape: shapeOf(child, definitions, visiting),
    })),
    marks: [],
  };
}

function pick(target, schema, keys) {
  for (const key of keys) if (schema[key] !== undefined) target[key] = schema[key];
  return target;
}
