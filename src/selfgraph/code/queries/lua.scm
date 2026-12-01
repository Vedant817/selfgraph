((variable_declaration (assignment_statement (variable_list . (identifier) @local.definition.import)
  (expression_list . (function_call name: (identifier) @_require
    arguments: (arguments . (string content: (_) @import.module))))))
  (#eq? @_require "require"))
(chunk (return_statement (expression_list . (identifier) @export.table)))
