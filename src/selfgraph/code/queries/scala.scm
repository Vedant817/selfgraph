(val_definition pattern: (identifier) @local.definition type: (_)? @local.type value: (_)? @local.value)
(val_definition pattern: (identifier) @local.definition value: (instance_expression (type_identifier) @local.type))
(var_definition pattern: (identifier) @local.definition type: (_)? @local.type value: (_)? @local.value)
(parameter name: (identifier) @local.definition type: (_) @local.type)
(class_parameter name: (identifier) @local.definition.field type: (_) @local.type)

(function_definition return_type: (_) @local.return) @local.owner
(extends_clause type: (_) @local.base)
