[(program) (function_definition) (method_declaration) (anonymous_function) (arrow_function)] @local.scope

(simple_parameter type: (_) @local.type name: (variable_name) @local.definition)
(assignment_expression left: (variable_name) @local.definition right: (_) @local.value)
((assignment_expression left: (member_access_expression object: (variable_name) @_this name: (name) @local.definition.field)
  right: (_) @local.value)
  (#eq? @_this "$this"))
(property_declaration type: (_) @local.type (property_element name: (variable_name (name) @local.definition.field)))

(method_declaration return_type: (_) @local.return) @local.owner
(function_definition return_type: (_) @local.return) @local.owner
(return_statement (_) @local.result)
(base_clause [(name) (qualified_name)] @local.base)

(namespace_use_clause [(name) (qualified_name)] @import.module alias: (name)? @local.definition.import)
