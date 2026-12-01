[(program) (class_body) (interface_body) (method_declaration) (constructor_declaration) (block) (lambda_expression)] @local.scope

(formal_parameter type: (_) @local.type name: (identifier) @local.definition)
(local_variable_declaration type: (_) @local.type
  declarator: (variable_declarator name: (identifier) @local.definition value: (_)? @local.value))
(field_declaration type: (_) @local.type
  declarator: (variable_declarator name: (identifier) @local.definition.field value: (_)? @local.value))
(enhanced_for_statement type: (_) @local.type name: (identifier) @local.definition)

(method_declaration type: (_) @local.return) @local.owner
(return_statement (_) @local.result)

(import_declaration (scoped_identifier scope: (_) @import.module name: (identifier) @import.name))
(import_declaration (scoped_identifier) @import.module @import.star (asterisk))
