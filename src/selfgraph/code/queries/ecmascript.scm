(variable_declarator name: (identifier) @local.definition value: (_) @local.value)
(variable_declarator name: (identifier) @local.definition value: (await_expression (_) @local.value))
(assignment_expression
  left: (member_expression object: (this) property: (property_identifier) @local.definition.field)
  right: (_) @local.value)
(for_in_statement left: (identifier) @local.definition.loop right: (_) @local.value)
(variable_declarator name: (identifier) @local.definition.loop value: (subscript_expression object: (_) @local.value))
(return_statement (_) @local.result)

(import_statement (import_clause (identifier) @import.default) source: (string (string_fragment) @import.module))
(import_statement
  (import_clause (named_imports (import_specifier name: (_) @import.name alias: (_)? @local.definition.import)))
  source: (string (string_fragment) @import.module))
(import_statement (import_clause (namespace_import (identifier) @local.definition.import))
  source: (string (string_fragment) @import.module))
(export_statement
  (export_clause (export_specifier name: (_) @import.name alias: (_)? @local.definition.import))
  source: (string (string_fragment) @import.module)) @import.reexport
(export_statement "*" . source: (string (string_fragment) @import.module @import.star)) @import.reexport
(export_statement "default" declaration: (_ name: (_) @export.default))
(export_statement "default" value: (identifier) @export.default)
((variable_declarator name: (identifier) @local.definition.import
  value: (call_expression function: (identifier) @_require arguments: (arguments . (string (string_fragment) @import.module))))
  (#eq? @_require "require"))
((variable_declarator name: (object_pattern (shorthand_property_identifier_pattern) @import.name)
  value: (call_expression function: (identifier) @_require arguments: (arguments . (string (string_fragment) @import.module))))
  (#eq? @_require "require"))
((call_expression function: (member_expression object: (identifier) @_app property: (property_identifier) @route.verb)
  arguments: (arguments . (string) @route.path (_) @route.handler .))
  (#any-of? @_app "app" "router")
  (#any-of? @route.verb "get" "post" "put" "patch" "delete"))
