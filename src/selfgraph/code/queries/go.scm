[(source_file) (function_declaration) (method_declaration) (func_literal) (block)] @local.scope

(parameter_declaration name: (identifier) @local.definition type: (_) @local.type)
(short_var_declaration left: (expression_list . (identifier) @local.definition)
  right: (expression_list . [(unary_expression operand: (_) @local.value) (_) @local.value]))
(var_spec name: (identifier) @local.definition type: (_) @local.type)
(var_spec name: (identifier) @local.definition value: (expression_list . (_) @local.value))
(field_declaration name: (field_identifier) @local.definition.field type: (_) @local.type)
(range_clause left: (expression_list (_) . (identifier) @local.definition.loop .) right: (_) @local.value)

(function_declaration
  result: [(parameter_list . (parameter_declaration type: (_) @local.return)) (_) @local.return]) @local.owner
(method_declaration
  result: [(parameter_list . (parameter_declaration type: (_) @local.return)) (_) @local.return]) @local.owner
(return_statement (expression_list . [(unary_expression operand: (_) @local.result) (_) @local.result]))

(import_spec name: (package_identifier)? @local.definition.import path: (_) @import.module)
(import_spec name: (dot) path: (_) @import.module @import.star)
