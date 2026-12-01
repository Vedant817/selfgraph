[(compilation_unit) (declaration_list) (method_declaration) (constructor_declaration) (block) (lambda_expression)] @local.scope

(parameter type: (_) @local.type name: (identifier) @local.definition)
(variable_declaration type: (_) @local.type
  (variable_declarator name: (identifier) @local.definition
    [(object_creation_expression) (invocation_expression) (identifier) (member_access_expression)]? @local.value))
(field_declaration (variable_declaration type: (_) @local.type
  (variable_declarator name: (identifier) @local.definition.field)))

(method_declaration returns: (_) @local.return) @local.owner
(return_statement (_) @local.result)
(base_list [(identifier) (qualified_name) (generic_name)] @local.base)
