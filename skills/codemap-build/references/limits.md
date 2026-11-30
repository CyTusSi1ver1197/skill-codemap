# Known limits

codemap reads source with patterns, not a compiler. It misses what is only decided at run time or by convention. When the map has no answer, fall back to a normal search for the cases below.

## Known misses of pattern parsing

| Area | Not seen |
|---|---|
| C# reflection | `Activator.CreateInstance`, `Type.GetType("...")`, `MethodInfo.Invoke` and other reflection-based creation or calls |
| Dependency injection | Services registered by convention or assembly scanning (Scrutor `Scan`, `AddClasses`, `AsImplementedInterfaces`), and factories that pick an implementation at run time |
| ASP.NET routing | Routes from conventions or `MapControllerRoute` patterns; only attribute routes (`[Route]`, `[HttpGet("...")]`) and minimal-API `Map*` calls with literal templates become route nodes |
| HTTP calls | URLs built at run time (string concatenation of variables, configuration lookups, URI builders) |
| MassTransit | Topology configured by convention (`ConfigureEndpoints`, endpoint name formatters, consumer scanning); only explicit `Publish`/`Send` and `IConsumer<T>` are linked |
| MediatR | Pipeline behaviours (`IPipelineBehavior<,>`), pre/post processors and notification ordering |
| Generated code | `*.g.cs`, `*.designer.cs`, `obj/`, `bin/` and similar generated files are skipped |
| webpack | Dynamic configs (functions, environment-dependent entries, merged configs); only literal `entry` objects are read |
| LESS | Mixins and variables are not linked; only `@import` is |
| JavaScript | Dynamic `import()` and `require()` with non-literal paths |
| Razor | Dependencies that appear only through `@inject` |
| Partial classes | Merged only by qualified name; parts in different namespaces or projects stay separate |
| Overloads | Calls are resolved by method name, not by signature; several candidates give AMBIGUOUS edges |
| Python | Dynamic imports (`importlib`, `__import__`, string-based plugin loading) |

## Other limits

- Communities and labels are heuristic (Louvain on weighted edges, per service); summaries come from the agent's model and can be wrong.
- Cross-service links rely on matching route templates and message type names; renamed or versioned routes may not match.
- Secret files are never read, and `appsettings*.json` keeps only key paths and URL host/path, so values that steer behaviour are not in the map.
