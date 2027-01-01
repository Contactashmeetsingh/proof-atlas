import Mathlib
open Lean Parser

/-! Print every token that can start a command in the pinned Lean and Mathlib.
The text check must ban each one, apart from the exceptions in `lean_check.md`. -/

run_cmd do
  let state := parserExtension.getState (← getEnv)
  let some commands := state.categories.find? `command
    | throwError "No command category"
  unless commands.tables.leadingParsers.isEmpty do
    throwError "A command has no fixed first token"
  for (token, _) in commands.tables.leadingTable.toList do
    IO.println (token.toString (escape := false))
