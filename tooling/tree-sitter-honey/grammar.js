/// <reference types="tree-sitter-cli/dsl" />

const PREC = {
  CATCH: 0,
  FALLBACK: 2,
  OR: 3,
  AND: 4,
  EQUALITY: 5,
  COMPARE: 6,
  BITWISE: 7,
  SHIFT: 8,
  ADD: 9,
  MULTIPLY: 10,
  PREFIX: 11,
  POSTFIX: 12,
};

const PRIMITIVE_TYPES = [
  "void", "noreturn", "anyopaque", "bool", "int", "uint", "float", "range",
  "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "isize", "usize",
  "f32", "f64", "c_char", "c_schar", "c_uchar", "c_short", "c_ushort",
  "c_int", "c_uint", "c_long", "c_ulong", "c_longlong", "c_ulonglong",
  "c_float", "c_double", "c_longdouble",
];

const MEMBER_KEYWORDS = [
  "test", "proc", "c_func", "struct", "c_struct", "opaque", "union", "enum",
  "distinct", "alias", "import", "return", "try", "catch", "mut", "null",
  "undefined", "orelse", "and", "or", "xor", "if", "while", "for", "inline",
  "break", "continue", "defer", "errdefer", "yield", "match", "else", "true",
  "false", "unreachable",
];

module.exports = grammar({
  name: "honey",

  extras: ($) => [/[ \t\r]/, $.comment],

  supertypes: ($) => [$._expression, $._type, $._statement],


  conflicts: ($) => [
    [$.record_literal, $.block],
    [$.if_statement],
    [$.break_statement],
    [$.continue_statement],
    [$.function_declaration, $.function_keyword],
    [$.expression_statement, $.record_initializer],
    [$.if_expression, $.expression_statement],
    [$.expression_statement, $.catch_expression],
    [$.binding_declaration, $.catch_expression],
    [$.argument_list, $.argument_list_grouped],
    [$._tuple_identifier, $.type_identifier],
    [$.record_field, $._tuple_identifier, $.type_identifier],
    [$._operand, $.catch_expression],
    [$._simple_statement, $._primary],
    [$._control_body, $._operand],
    [$.labeled_block, $.for_statement, $.while_statement, $._primary],
    [$._primary, $._range_bound],
    [$.labeled_block, $._primary],
    [$.if_statement, $._primary],
    [$.if_statement, $.if_expression, $._primary],
    [$.if_expression, $._primary],
    [$._primary, $.member_name],
    [$._statement, $._primary],
    [$.binding_declaration, $._primary],
    [$.labeled_block, $._range_bound],
    [$._operand, $._range_bound],
    [$._operand, $._operand_grouped],
    [$._operand, $._operand_guard],
    [$._statement, $._operand],
    [$.opaque_type, $.member_name],
    [$.boolean_literal, $.member_name],
    [$.null_literal, $.member_name],
    [$.undefined_literal, $.member_name],
  ],

  rules: {
    source_file: ($) => repeat(choice($._newline, $.declaration, $.import_declaration)),

    declaration: ($) => seq(
      optional(seq(field("visibility", $.visibility_modifier), optional($._newline))),
      choice($.function_declaration, $.test_declaration, $.record_declaration,
        $.enum_declaration, $.opaque_declaration, $.distinct_declaration,
        $.alias_declaration, $.binding_declaration),
    ),

    visibility_modifier: (_) => seq("@", "hide", optional(seq(":", choice("file", "package")))),

    import_declaration: ($) => seq(
      optional("test"),
      optional(seq(field("alias", $.identifier), "::")),
      "import", field("path", $.string_literal),
    ),

    function_declaration: ($) => choice(
      seq(field("name", $.identifier), field("kind", alias("proc", $.function_keyword)),
        field("parameters", $.parameter_list), field("result", $._type), field("body", $.block)),
      seq(field("name", $.identifier), field("kind", alias("c_func", $.function_keyword)),
        field("parameters", $.parameter_list), field("result", $._type)),
    ),

    function_keyword: (_) => choice("proc", "c_func"),

    parameter_list: ($) => seq(
      "(", optional($._newline),
      optional(seq($.parameter_group,
        repeat(seq(choice(seq(",", optional($._newline)), $._newline), $.parameter_group)),
        optional(seq(",", optional($._newline))))),
      optional("..."), optional($._newline), ")",
    ),

    parameter_group: ($) => seq(
      repeat(seq(optional("$"), field("name", $.identifier), ",")),
      optional("$"), field("name", $.identifier), field("type", $._type),
    ),

    test_declaration: ($) => seq(field("name", $.identifier), "test", field("body", $.block)),

    record_declaration: ($) => prec(2, seq(
      field("name", $.identifier), "::", choice(
        seq(field("kind", choice("struct", "c_struct")), optional($._newline), field("body", $.record_body)),
        $._union_definition,
      ),
    )),

    record_body: ($) => seq("{", optional($._newline),
      optional(separated(choice($.record_field, $.tuple_field), $._newline)),
      optional($._newline), "}"),
    _union_definition: ($) => seq(field("kind", "union"), choice(
      seq("(", field("tag", choice("enum", $._type)), ")", optional($._newline),
        field("body", alias($._tagged_union_body, $.record_body))),
      seq(optional($._newline), field("body", alias($._union_body, $.record_body))),
    )),
    _tagged_union_body: ($) => seq("{", optional($._newline),
      optional(separated(alias($._tagged_union_field, $.record_field), $._newline)), optional($._newline), "}"),
    _union_body: ($) => seq("{", optional($._newline),
      optional(separated(alias($._union_field, $.record_field), $._newline)), optional($._newline), "}"),
    _tagged_union_field: ($) => seq(field("name", $.member_name), field("type", $._type)),
    _union_field: ($) => seq(field("name", $.identifier), field("type", $._type)),


    record_field: ($) => seq(
      choice(field("name", $.identifier),
        prec.dynamic(1, seq(field("name", $.identifier), repeat1(seq(",", field("name", $.identifier)))))),
      field("type", $._type),
      optional(seq("=", field("default", $._expression))),
    ),

    tuple_field: ($) => seq(field("type", choice($._type, alias($._tuple_identifier, $.type_identifier))),
      optional(seq("=", field("default", $._expression)))),
    _tuple_identifier: ($) => $.identifier,

    enum_declaration: ($) => prec(2, seq(
      field("name", $.identifier), "::", "enum",
      optional(seq("(", field("backing", $._type), ")")),
      optional($._newline), field("body", $.enum_body),
    )),

    enum_body: ($) => seq("{", optional($._newline),
      optional(separated($.enum_member, $._newline)), optional($._newline), "}"),

    enum_member: ($) => seq(field("name", $.member_name), optional(seq("=", field("value", $._expression)))),

    opaque_declaration: ($) => prec(2, seq(field("name", $.identifier), "::", "opaque")),
    distinct_declaration: ($) => prec(2, seq(field("name", $.identifier), "::", "distinct", field("type", $._type))),
    alias_declaration: ($) => prec(2, seq(field("name", $.identifier), "::", "alias", field("type", $._type))),

    binding_declaration: ($) => seq(
      field("name", $.identifier), optional(field("type", $._type)),
      field("operator", choice("::", ":=")),
      field("value", choice($._expression, seq($._newline, $.multiline_string_literal))),
    ),

    _type: ($) => choice(
      $.sum_type, $.fallible_type, $.optional_type, $.pointer_type, $.array_type,
      $.function_type, $.parenthesized_type, $.inline_enum_type, $.inline_union_type,
      $.anonymous_struct_type, $.opaque_type, $.distinct_type, $.alias_type,
      $.type_call, $.type_selection, $.type_identifier, $.primitive_type,
    ),

    // A leading pipe includes its newline so type continuations do not
    // consume declaration or record-field separators.
    sum_type: ($) => prec.left(1, seq(
      field("left", $._type), choice("|", alias(token(seq(/\n[ \t\r\n]*/, "|")), "|")),
      optional($._newline), field("right", $._type),
    )),

    fallible_type: ($) => prec.right(0, seq(field("result", $._type), field("error", $.error_channel))),
    error_channel: ($) => prec.right(seq("!", $._type)),
    optional_type: ($) => prec.right(PREC.PREFIX, seq("?", field("type", $._type))),
    pointer_type: ($) => prec.right(PREC.PREFIX, seq(
      field("operator", choice("@", "*")), optional("mut"), field("type", $._type),
    )),

    array_type: ($) => prec.right(PREC.PREFIX, seq(
      "[", optional($._newline), optional(field("length", $._expression)),
      optional(seq(";", field("sentinel", $._expression))), optional($._newline), "]",
      optional("mut"), field("type", $._type),
    )),

    function_type: ($) => prec.right(seq(
      field("kind", $.function_keyword), field("parameters", $.parameter_list), field("result", $._type),
    )),

    parenthesized_type: ($) => seq("(", optional($._newline), $._type, optional($._newline), ")"),
    inline_enum_type: ($) => seq("enum", optional(seq("(", $._type, ")")), optional($._newline), $.enum_body),
    inline_union_type: ($) => $._union_definition,
    anonymous_struct_type: ($) => seq(choice("struct", "c_struct"), optional($._newline), field("body", $.record_body)),
    opaque_type: (_) => "opaque",
    distinct_type: ($) => prec.right(-1, seq("distinct", $._type)),
    alias_type: ($) => prec.right(-1, seq("alias", $._type)),

    type_call: ($) => prec(PREC.POSTFIX, seq(
      field("function", choice($.type_identifier, $.type_call, $.type_selection)),
      field("arguments", $.argument_list),
    )),
    type_selection: ($) => prec(PREC.POSTFIX, seq(
      field("value", choice($.type_call, $.type_selection)), ".", field("field", $.member_name),
    )),
    type_identifier: ($) => prec.right(seq($.identifier,
      repeat(seq(".", field("name", alias($.member_name, $.identifier)))))),
    primitive_type: (_) => token(choice(...PRIMITIVE_TYPES)),

    _statement: ($) => choice(
      $.binding_declaration, $.assignment_statement, $.return_statement, $.yield_statement,
      $.if_statement, $.for_statement, $.while_statement, $.match_statement,
      $.defer_statement, $.break_statement, $.continue_statement, $.unreachable_literal,
      $.block, $.expression_statement,
    ),

    block: ($) => seq("{", optional($._newline), optional(seq(
      $._statement, repeat(seq($._newline, $._statement)), optional($._newline),
    )), "}"),

    labeled_block: ($) => seq(field("label", $.identifier), ":", field("body", choice($.block, $.if_expression, $.match_statement))),

    assignment_statement: ($) => prec.right(1, seq(
      field("target", $._expression),
      field("operator", $._assignment_operator),
      field("value", $._expression),
    )),
    _assignment_operator: (_) => choice("=", "+=", "-=", "*=", "/=", "&=", "|=", "xor=", "<<=", ">>=", "<<|="),
    return_statement: ($) => prec.right(seq("return", optional(field("value", $._expression)))),
    yield_statement: ($) => prec.right(seq("yield", optional(seq(":", field("label", $.identifier))), optional(field("value", $._expression)))),
    break_statement: ($) => seq("break", optional(seq(":", field("label", $.identifier)))),
    continue_statement: ($) => seq("continue", optional(seq(":", field("label", $.identifier)))),

    defer_statement: ($) => prec.right(choice(
      seq("defer", optional($._newline), field("statement", $._statement)),
      seq("errdefer", optional(field("capture", $.capture_list)), optional($._newline), field("statement", $._statement)),
    )),

    if_statement: ($) => prec.dynamic(1, seq(
      "if", field("condition", choice(prec(PREC.POSTFIX + 1, $.parenthesized_expression), $._expression_guard)), optional(field("capture", $.conditional_capture)),
      optional($._newline), field("consequence", $._control_body),
      optional(seq(optional($._newline), "else", optional($._newline), field("alternative", $._control_body))),
    )),

    if_expression: ($) => prec.right(seq(
      "if", field("condition", choice(prec(PREC.POSTFIX + 1, $.parenthesized_expression), $._expression_guard)), optional(field("capture", $.conditional_capture)),
      optional($._newline), field("consequence", $._expression),
      optional($._newline), "else", optional($._newline), field("alternative", $._expression),
    )),

    conditional_capture: ($) => seq("|", field("name", $.identifier), "|"),

    for_statement: ($) => seq(
      optional(seq(field("label", $.identifier), ":")), optional("inline"), "for", optional($._newline),
      field("iterable", $._expression_guard), field("capture", $.loop_capture),
      optional($._newline), field("body", $._control_body),
    ),
    loop_capture: ($) => seq("|", optional("@"), field("item", $.identifier), optional(seq(",", field("index", $.identifier))), "|"),

    while_statement: ($) => seq(
      optional(seq(field("label", $.identifier), ":")), "while", field("condition", $._expression_guard),
      optional(field("capture", $.conditional_capture)),
      choice(
        seq(":", field("update", $.while_update), optional($._newline), field("body", $.block)),
        seq(optional($._newline), field("body", $._control_body)),
      ),
    ),
    while_update: ($) => choice(
      alias($._guard_assignment, $.assignment_statement),
      alias($._guard_expression_statement, $.expression_statement),
    ),
    _guard_assignment: ($) => prec.right(1, seq(
      field("target", $._expression_guard), field("operator", $._assignment_operator), field("value", $._expression_guard),
    )),
    _guard_expression_statement: ($) => $._expression_guard,

    match_statement: ($) => seq("match", optional($._newline), field("subject", $._expression_guard),
      optional($._newline), "{", optional($._newline),
      optional(separated(field("arm", $.match_arm), $._newline)), optional($._newline), "}"),

    match_arm: ($) => seq(
      choice(seq(field("pattern", $._expression_guard),
        repeat(seq(",", optional($._newline), field("pattern", $._expression_guard))),
        optional(field("capture", $.match_capture))),
        "else", seq("inline", field("capture", $.inline_match_capture))),
      ":", optional($._newline), field("body", $._control_body),
    ),
    match_capture: ($) => seq("|", field("name", $.identifier), "|"),
    inline_match_capture: ($) => seq("|", field("value", $.identifier), optional(seq(",", field("tag", $.identifier))), "|"),
    capture_list: ($) => seq("|", $.identifier, "|"),

    _control_body: ($) => choice(prec.dynamic(1, $.block), $._simple_statement),
    _simple_statement: ($) => choice(
      $.binding_declaration, $.assignment_statement, $.return_statement, $.yield_statement,
      $.break_statement, $.continue_statement, $.unreachable_literal, $.defer_statement,
      $.if_statement, $.for_statement, $.while_statement, $.match_statement, $.expression_statement,
    ),
    expression_statement: ($) => $._expression,

    _primary: ($) => choice(
      $.subscript_expression, $.if_expression, $.match_statement, $.optional_type, $.pointer_type, $.array_type,
      $.function_type, $.inline_enum_type, $.inline_union_type, $.opaque_type,
      $.distinct_type, $.alias_type, $.anonymous_struct_type,
      $.parenthesized_expression, $.array_literal, $.enum_literal, $.primitive_type,
      $.identifier, $.integer_literal, $.float_literal, $.character_literal,
      $.string_literal, $.multiline_string_literal, $.boolean_literal, $.null_literal, $.undefined_literal,
    ),

    ...expressionRules(""),
    ...expressionRules("_grouped"),
    ...expressionRules("_guard"),

    range_expression: ($) => seq(
      field("start", $._range_bound), field("operator", choice("..", "..=")), field("end", $._range_bound),
    ),
    _range_bound: ($) => choice(
      $.parenthesized_expression, $.call_expression, $.field_expression, $.subscript_expression,
      $.struct_literal_expression, $.identifier, $.integer_literal, $.float_literal,
      $.string_literal, $.character_literal, $.boolean_literal,
    ),

    catch_expression: ($) => prec.right(PREC.CATCH, seq(
      field("value", $._expression), "catch", optional(field("capture", $.capture_list)),
      optional($._newline), field("fallback", choice(
        prec.dynamic(2, $.block), prec.dynamic(2, $.labeled_block),
        prec.dynamic(1, $._expression), $._fallback_statement,
      )),
    )),
    orelse_expression: ($) => prec.left(PREC.FALLBACK, seq(
      field("value", $._expression), "orelse", optional($._newline),
      field("fallback", choice(prec.dynamic(1, $._operand), $._fallback_statement)),
    )),
    _fallback_statement: ($) => choice($.return_statement, $.yield_statement,
      $.break_statement, $.continue_statement, $.unreachable_literal,
      $.assignment_statement, $.binding_declaration, $.if_statement,
      $.while_statement, $.for_statement, $.defer_statement),

    argument_list: ($) => argumentsRule($, false),
    argument_list_grouped: ($) => argumentsRule($, true),

    subscript_expression: ($) => prec.left(PREC.POSTFIX, seq(field("value", $._operand), "[",
      choice(field("index", $._slice_bound),
        seq(optional(field("start", $._slice_bound)), "..", optional(field("end", $._expression)),
          optional(seq(";", field("sentinel", $._expression))))), "]")),
    _slice_bound: ($) => choice($._operand, $.orelse_expression, alias($._fallible_expression, $.fallible_type)),

    parenthesized_expression: ($) => seq("(", optional($._newline), $._expression_grouped, optional($._newline), ")"),
    array_literal: ($) => seq("[", optional($._newline), optional(seq(
      $._expression, repeat(seq(continued(","), optional($._newline), $._expression)), optional(continued(",")),
    )), optional($._newline), "]"),

    record_literal: ($) => seq("{", optional($._newline), optional(seq(
      $.record_initializer, repeat(seq(",", optional($._newline), $.record_initializer)), optional(","),
    )), optional($._newline), "}"),
    record_initializer: ($) => choice(seq(field("name", $.member_name), "=", field("value", $._expression)), $._expression),
    enum_literal: ($) => seq(".", field("name", $.member_name)),

    boolean_literal: (_) => choice("true", "false"),
    null_literal: (_) => "null",
    undefined_literal: (_) => "undefined",
    unreachable_literal: (_) => "unreachable",
    integer_literal: (_) => /0[bB][01]+|0[oO][0-7]+|0[xX][0-9a-fA-F]+|[0-9]+/,
    float_literal: (_) => /[0-9]+\.[0-9]+/,
    character_literal: (_) => token(/'([^'\\\n]|\\[0nrt\\'])'/),
    string_literal: (_) => token(seq('"', repeat(choice(/[^"\\\n]/, /\\[^\n]/)), '"')),
    _newline: (_) => prec.right(repeat1(/\n+/)),
    multiline_string_literal: (_) => token(/`[^\n]*(\n[ \t]*`[^\n]*)*/),
    member_name: ($) => choice(alias($.identifier, "identifier"), alias($.primitive_type, "primitive_type"), ...MEMBER_KEYWORDS),
    identifier: (_) => /[a-zA-Z_][a-zA-Z0-9_]*|@"[a-zA-Z_][a-zA-Z0-9_]*"/,
    comment: (_) => token(seq("#", /[^\n]*/)),
  },
});


function separated(rule, newline) {
  return seq(rule, repeat(seq(choice(seq(",", optional(newline)), newline), rule)), optional(seq(",", optional(newline))));
}

function expressionRules(suffix) {
  const grouped = suffix === "_grouped";
  const guard = suffix === "_guard";
  const expression = ($) => $[`_operand${suffix}`];
  const node = ($, name) => suffix ? alias($[`${name}${suffix}`], $[name]) : $[name];
  const rules = {
    [`_fallible_expression${suffix}`]: ($) => prec.right(1, seq(
      field("result", expression($)), field("error", $.error_channel),
    )),
    [`_expression${suffix}`]: ($) => choice(expression($),
      $.range_expression, $.catch_expression, $.orelse_expression,
      alias($[`_fallible_expression${suffix}`], $.fallible_type)),
    [`_operand${suffix}`]: ($) => choice(
      ...["binary_expression", "unary_expression", "call_expression"].map((name) => node($, name)),
      grouped ? $.field_expression : node($, "field_expression"),
      grouped ? $.postfix_expression : node($, "postfix_expression"),
      ...(guard ? [] : [$.struct_literal_expression, $.block, $.labeled_block, $.record_literal]),
      $._primary,
    ),
    [`binary_expression${suffix}`]: ($) => choice(...[
      [PREC.OR, ["or"]], [PREC.AND, ["and"]], [PREC.EQUALITY, ["==", "!="]],
      [PREC.COMPARE, ["<", "<=", ">", ">="]],
      [PREC.BITWISE, guard ? ["&", "xor"] : ["&", "xor", "|"]],
      [PREC.SHIFT, ["<<", ">>", "<<|"]], [PREC.ADD, ["+", "-"]], [PREC.MULTIPLY, ["*", "/"]],
    ].map(([precedence, operators]) => prec.left(precedence, seq(
      field("left", expression($)),
      field("operator", grouped ? continued(...operators) : operators.length === 1 ? operators[0] : choice(...operators)),
      ...(grouped ? [optional($._newline)] : []), field("right", expression($)),
    )))),
    [`unary_expression${suffix}`]: ($) => prec.right(PREC.PREFIX, seq(
      field("operator", choice("-", "&", "!", "~", "$", "try")),
      ...(grouped ? [optional($._newline)] : []), field("operand", expression($)),
    )),
    [`call_expression${suffix}`]: ($) => prec.left(PREC.POSTFIX, seq(
      field("function", grouped ? $._operand : expression($)), optional(field("intrinsic", token.immediate("!"))),
      field("arguments", grouped ? alias($.argument_list_grouped, $.argument_list) : $.argument_list),
    )),
    ...(!grouped ? {
      [`field_expression${suffix}`]: ($) => prec.left(PREC.POSTFIX, seq(
        field("value", expression($)), ".", field("field", choice($.member_name, $.integer_literal)),
      )),
      [`postfix_expression${suffix}`]: ($) => prec.left(PREC.POSTFIX, seq(
        field("value", expression($)), field("operator", choice("^", "?")),
      )),
    } : {}),
  };
  if (!suffix) rules.struct_literal_expression = ($) =>
    prec.left(PREC.POSTFIX, seq(field("type", $._operand), field("value", $.record_literal)));
  return rules;
}

function continued(...tokens) {
  return choice(...tokens.flatMap((text) => [text, alias(token(seq(/\n[ \t\r\n]*/, text)), text)]));
}

function argumentsRule($, grouped) {
  return seq(grouped ? continued("(") : "(", optional($._newline), optional(seq(
    $._expression_grouped,
    repeat(seq(continued(","), optional($._newline), $._expression_grouped)),
    optional(continued(",")),
  )), optional($._newline), ")");
}
