[(source_file) (function_item) (closure_expression) (block)] @local.scope

(parameter pattern: (identifier) @local.definition type: (_) @local.type)
(let_declaration pattern: (identifier) @local.definition type: (_)? @local.type value: (_)? @local.value)
(let_declaration pattern: (identifier) @local.definition value: (struct_expression name: (_) @local.type))
(let_declaration pattern: (identifier) @local.definition
  value: [(try_expression (_) @local.value) (await_expression (_) @local.value) (reference_expression value: (_) @local.value)])
(field_declaration name: (field_identifier) @local.definition.field type: (_) @local.type)
(for_expression pattern: (identifier) @local.definition.loop value: (_) @local.value)

(function_item return_type: (_) @local.return) @local.owner
(function_signature_item return_type: (_) @local.return) @local.owner
(impl_item trait: (_) @local.base type: (_) @local.owner)
(trait_item bounds: (trait_bounds (_) @local.base))

(use_declaration argument: (identifier) @import.module)
(use_declaration argument: (scoped_identifier path: (_) @import.module name: (identifier) @import.name))
(use_declaration argument: (use_as_clause path: (scoped_identifier path: (_) @import.module name: (identifier) @import.name)
  alias: (identifier) @local.definition.import))
(use_declaration argument: (scoped_use_list path: (_) @import.module list: (use_list (identifier) @import.name)))
(use_declaration argument: (scoped_use_list path: (_) @import.module list: (use_list (self))))
(use_declaration argument: (scoped_use_list path: (_) @import.module
  list: (use_list (use_as_clause path: (identifier) @import.name alias: (identifier) @local.definition.import))))
(use_declaration argument: (use_wildcard (_) @import.module @import.star))
