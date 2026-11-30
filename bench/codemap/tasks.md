# codemap benchmark tasks

Ten location-finding tasks. Before a run, replace every `<...>` in `prompt` and `expected` with real names from the pinned repo (see RUNBOOK.md).
`expected` is `<repo-relative path> :: <symbol>`; a run succeeds when the expected path appears in the agent's answer.
`run_claude_code.py` reads the `## T<n>` sections and their `- kind:`, `- prompt:`, `- expected:` lines; keep that layout.

## T1
- kind: T1 HTTP endpoint handler for a route
- prompt: Which controller action handles the HTTP route `<VERB> <route>`? Answer with the file path (relative to the repo root) and the method name. Do not change any files.
- expected: <path/to/Controller.cs> :: <Controller.Action>

## T2
- kind: T2 consumer of a message
- prompt: Which class consumes the integration event `<EventName>`? Answer with the file path and the class name. Do not change any files.
- expected: <path/to/Consumer.cs> :: <ConsumerClass>

## T3
- kind: T3 MediatR handler for a command
- prompt: Where is the MediatR handler for the command `<CommandName>`? Answer with the file path and the handler class. Do not change any files.
- expected: <path/to/CommandHandler.cs> :: <HandlerClass.Handle>

## T4
- kind: T4 Razor view for an MVC action
- prompt: Which Razor view (or Blazor page) renders the `<Controller>.<Action>` action / the `<page>` page? Answer with the file path. Do not change any files.
- expected: <path/to/View.cshtml> :: <view>

## T5
- kind: T5 which bundle/page loads a component
- prompt: Which page or bundle loads the UI component `<ComponentName>`? Answer with the file path of the page or bundle entry. Do not change any files.
- expected: <path/to/page-or-entry> :: <bundle or page>

## T6
- kind: T6 style source for a component
- prompt: Where are the styles (LESS/CSS/SCSS source, not compiled output) for `<component or page>` defined? Answer with the file path. Do not change any files.
- expected: <path/to/styles.less> :: <selector>

## T7
- kind: T7 gateway route to downstream controller
- prompt: The API gateway exposes `<upstream route>`. Which downstream service controller action finally handles it? Answer with the file path and the method name. Do not change any files.
- expected: <path/to/Controller.cs> :: <Controller.Action>

## T8
- kind: T8 implementation of an injected interface
- prompt: Which class implements the interface `<IInterface>` that is injected into `<Consumer>`? Answer with the file path and the class name. Do not change any files.
- expected: <path/to/Implementation.cs> :: <Class>

## T9
- kind: T9 where an aggregate is persisted
- prompt: Where is the `<Aggregate>` aggregate saved to the database (repository method)? Answer with the file path and the method name. Do not change any files.
- expected: <path/to/Repository.cs> :: <Repository.Method>

## T10
- kind: T10 cross-service chain from a UI action to persistence
- prompt: When a user does `<UI action>` in the web app, which code in which service finally persists the result? Answer with the file path and the method name of the persisting code. Do not change any files.
- expected: <path/to/Repository.cs> :: <Repository.Method>
