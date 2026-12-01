[(function_definition) (macro_definition) (do_clause) (let_statement) (arrow_function_expression) (for_statement)
  (while_statement) (comprehension_expression)] @local.scope
(assignment . [(call_expression) (where_expression) (typed_expression . (call_expression))]) @local.scope

(signature (call_expression
  (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)
  (splat_expression . (identifier) @local.definition)
  (named_argument . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])])))
(signature (_ . (call_expression
  (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)
  (splat_expression . (identifier) @local.definition)
  (named_argument . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])]))))
(assignment . (call_expression
  (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)
  (splat_expression . (identifier) @local.definition)
  (named_argument . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])])))
(assignment . (where_expression . (call_expression
  (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)
  (splat_expression . (identifier) @local.definition)
  (named_argument . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])]))))
(assignment . (typed_expression . (call_expression
  (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)
  (splat_expression . (identifier) @local.definition)
  (named_argument . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])]))))
(do_clause (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)]))
(arrow_function_expression . [(identifier) @local.definition (typed_expression . (identifier) @local.definition)])
(arrow_function_expression
  . (argument_list [(identifier) @local.definition (typed_expression . (identifier) @local.definition)]))
(assignment . (identifier) @local.definition (operator) (_) @local.value)
(for_binding . [(identifier) @local.definition (tuple_expression (identifier) @local.definition)])
(let_binding . (identifier) @local.definition)
