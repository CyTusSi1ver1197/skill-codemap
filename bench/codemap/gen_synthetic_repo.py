"""Generate a synthetic microservices repo for codemap performance runs (bench only, not shipped).

python bench/codemap/gen_synthetic_repo.py --out DIR [--files 8000] [--big 20] [--seed 1]

Services Svc<i> with Domain/Application/Infrastructure/Api projects, controllers with routes, MediatR handlers,
MassTransit consumers, a WebMVC app with cshtml views, JSX components, LESS, webpack.config.js, docker-compose.yml
and ocelot.json. Exactly --files files; --big of the C# entity files are 4,000 lines long.
"""
import argparse
import json
import random
import sys
from pathlib import Path

UNITS_PER_SVC = 40  # 10 files per unit -> ~400 files per service
BIG_LINES = 4000

CSPROJ = '<Project Sdk="Microsoft.NET.Sdk{web}">\n  <ItemGroup>\n{refs}  </ItemGroup>\n</Project>\n'
REF = '    <ProjectReference Include="..\\{p}\\{p}.csproj" />\n'


def entity(svc, k, rnd, big):
    head = [f"using System;", "", f"namespace {svc}.Domain;", "", f"public class Entity{k}", "{",
            "    public Guid Id { get; private set; } = Guid.NewGuid();", ""]
    body, m = [], 0
    target = BIG_LINES - len(head) - 1 if big else 6 * rnd.randint(3, 8)
    while len(body) + 6 <= target:
        call = f"        Step{m - 1}(x);" if m else "        x++;"
        body += [f"    public int Step{m}(int x)", "    {", call, f"        return x + {rnd.randint(1, 99)};", "    }", ""]
        m += 1
    body += [""] * (target - len(body))
    return "\n".join(head + body + ["}"]) + "\n"


def unit_files(svc, k, rnd, big):
    lo = svc.lower()
    d, a, i, api = (f"src/Services/{svc}/{svc}.{p}" for p in ("Domain", "Application", "Infrastructure", "Api"))
    web = "src/Web/WebMVC"
    yield f"{d}/Entity{k}.cs", entity(svc, k, rnd, big)
    yield f"{d}/IEntity{k}Repository.cs", (
        f"using System.Threading.Tasks;\n\nnamespace {svc}.Domain;\n\npublic interface IEntity{k}Repository\n{{\n"
        f"    Task AddAsync(Entity{k} e);\n}}\n")
    yield f"{i}/Entity{k}Repository.cs", (
        f"using System.Threading.Tasks;\nusing {svc}.Domain;\n\nnamespace {svc}.Infrastructure;\n\n"
        f"public class Entity{k}Repository : IEntity{k}Repository\n{{\n    public Task AddAsync(Entity{k} e)\n    {{\n"
        f"        e.Step0(1);\n        return Task.CompletedTask;\n    }}\n}}\n")
    yield f"{a}/Commands/CreateEntity{k}Command.cs", (
        f"using System;\nusing MediatR;\n\nnamespace {svc}.Application.Commands;\n\n"
        f"public record CreateEntity{k}Command(int Value) : IRequest<Guid>;\n")
    yield f"{a}/Commands/CreateEntity{k}CommandHandler.cs", (
        f"using System;\nusing System.Threading;\nusing System.Threading.Tasks;\nusing MediatR;\nusing {svc}.Domain;\n\n"
        f"namespace {svc}.Application.Commands;\n\n"
        f"public class CreateEntity{k}CommandHandler : IRequestHandler<CreateEntity{k}Command, Guid>\n{{\n"
        f"    private readonly IEntity{k}Repository _repo;\n\n"
        f"    public CreateEntity{k}CommandHandler(IEntity{k}Repository repo)\n    {{\n        _repo = repo;\n    }}\n\n"
        f"    public async Task<Guid> Handle(CreateEntity{k}Command request, CancellationToken ct)\n    {{\n"
        f"        var e = new Entity{k}();\n        await _repo.AddAsync(e);\n        return e.Id;\n    }}\n}}\n")
    yield f"{a}/IntegrationEvents/Entity{k}RequestedConsumer.cs", (
        f"using System.Threading.Tasks;\nusing MassTransit;\nusing MediatR;\nusing {svc}.Application.Commands;\n\n"
        f"namespace {svc}.Application.IntegrationEvents;\n\npublic record Entity{k}RequestedEvent(int Value);\n\n"
        f"public class Entity{k}RequestedConsumer : IConsumer<Entity{k}RequestedEvent>\n{{\n"
        f"    private readonly IMediator _mediator;\n\n"
        f"    public Entity{k}RequestedConsumer(IMediator mediator)\n    {{\n        _mediator = mediator;\n    }}\n\n"
        f"    public async Task Consume(ConsumeContext<Entity{k}RequestedEvent> ctx)\n    {{\n"
        f"        await _mediator.Send(new CreateEntity{k}Command(ctx.Message.Value));\n    }}\n}}\n")
    yield f"{api}/Controllers/Entity{k}Controller.cs", (
        f"using System;\nusing System.Threading.Tasks;\nusing MediatR;\nusing Microsoft.AspNetCore.Mvc;\n"
        f"using {svc}.Application.Commands;\n\nnamespace {svc}.Api.Controllers;\n\n[ApiController]\n"
        f'[Route("api/entity{k}")]\npublic class Entity{k}Controller : ControllerBase\n{{\n'
        f"    private readonly IMediator _mediator;\n\n"
        f"    public Entity{k}Controller(IMediator mediator)\n    {{\n        _mediator = mediator;\n    }}\n\n"
        f"    [HttpPost]\n    public async Task<IActionResult> Create([FromBody] CreateEntity{k}Command command)\n    {{\n"
        f"        return Ok(await _mediator.Send(new CreateEntity{k}Command(command.Value)));\n    }}\n\n"
        f'    [HttpGet("{{id:guid}}")]\n    public IActionResult Get(Guid id)\n    {{\n        return Ok(id);\n    }}\n}}\n')
    yield f"{web}/Views/{svc}/Entity{k}.cshtml", (
        f'@{{\n    ViewData["Title"] = "Entity{k}";\n}}\n\n<h1>Entity{k}</h1>\n<div id="{lo}-entity{k}"></div>\n'
        f'<partial name="_Row" />\n\n@section Scripts {{\n    <script src="~/dist/{lo}.js"></script>\n}}\n')
    yield f"{web}/src/{lo}/Entity{k}List.jsx", (
        f"import React, {{ useEffect }} from 'react';\nimport './entity{k}.less';\n\n"
        f"export default function Entity{k}List({{ id }}) {{\n    useEffect(() => {{\n"
        f"        fetch(`/{lo}/api/entity{k}/${{id}}`);\n    }}, [id]);\n"
        f'    return <ul className="entity{k}"></ul>;\n}}\n')
    yield f"{web}/src/{lo}/entity{k}.less", f"@import '../shared/vars.less';\n\n.entity{k} {{\n    color: @brand;\n}}\n"


def service_files(svc):
    base = f"src/Services/{svc}"
    projects = {"Domain": [], "Application": ["Domain"], "Infrastructure": ["Application", "Domain"],
                "Api": ["Application", "Infrastructure"]}
    for p, refs in projects.items():
        yield f"{base}/{svc}.{p}/{svc}.{p}.csproj", CSPROJ.format(
            web=".Web" if p == "Api" else "", refs="".join(REF.format(p=f"{svc}.{r}") for r in refs))
    yield f"{base}/{svc}.Api/Program.cs", (
        f"using MediatR;\n\nvar builder = WebApplication.CreateBuilder(args);\nbuilder.Services.AddControllers();\n"
        f"var app = builder.Build();\napp.MapControllers();\napp.Run();\n")


def generate(out: Path, files: int, big: int, seed: int) -> int:
    rnd = random.Random(seed)
    n_svc = max(1, -(-files // (UNITS_PER_SVC * 10 + 5)))
    svcs = [f"Svc{i}" for i in range(n_svc)]
    web = "src/Web/WebMVC"
    fixed = [
        ("docker-compose.yml", "services:\n" + "".join(
            f"  {s.lower()}-api:\n    build:\n      context: src/Services/{s}/{s}.Api\n" for s in svcs)
            + "  webmvc:\n    build: src/Web/WebMVC\n"),
        ("src/ApiGateways/Web.Bff/Web.Bff.csproj", CSPROJ.format(web=".Web", refs="")),
        ("src/ApiGateways/Web.Bff/ocelot.json", json.dumps({"Routes": [
            {"UpstreamPathTemplate": f"/{s.lower()}/api/entity{k}/{{id}}", "UpstreamHttpMethod": ["GET"],
             "DownstreamPathTemplate": f"/api/entity{k}/{{id}}", "DownstreamScheme": "http",
             "DownstreamHostAndPorts": [{"Host": f"{s.lower()}-api", "Port": 80}]}
            for s in svcs for k in range(UNITS_PER_SVC)]}, indent=2) + "\n"),
        (f"{web}/WebMVC.csproj", CSPROJ.format(web=".Web", refs="")),
        (f"{web}/webpack.config.js", "const path = require('path');\n\nmodule.exports = {\n    entry: { "
            + ", ".join(f"{s.lower()}: './src/{s.lower()}/index.jsx'" for s in svcs)
            + " },\n    output: { path: path.resolve(__dirname, 'wwwroot/dist'), filename: '[name].js' },\n};\n"),
        (f"{web}/src/shared/vars.less", "@brand: #336699;\n"),
        (f"{web}/Views/Shared/_Row.cshtml", "<tr><td>row</td></tr>\n"),
        ("README.md", "# Synthetic shop\n\nGenerated for codemap performance runs.\n"),
    ]
    for s in svcs:
        fixed.append((f"{web}/src/{s.lower()}/index.jsx", "import React from 'react';\n" + "".join(
            f"import Entity{k}List from './Entity{k}List';\n" for k in range(UNITS_PER_SVC))))

    def stream():
        yield from fixed
        for s in svcs:
            yield from service_files(s)
        k = 0
        while True:
            for s in svcs:
                yield from unit_files(s, k, rnd, False)
            k += 1

    written, big_left = 0, big
    for rel, text in stream():
        if written >= files:
            break
        if big_left and rel.endswith(".cs") and "/Entity" in rel and ".Domain/" in rel:
            svc, k = rel.split("/")[2], int(rel.rsplit("Entity", 1)[1][:-3])
            text, big_left = entity(svc, k, rnd, True), big_left - 1
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        written += 1
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--files", type=int, default=8000)
    ap.add_argument("--big", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        print(f"gen: {out} is not empty", file=sys.stderr)
        return 2
    n = generate(out, a.files, a.big, a.seed)
    print(f"gen: wrote {n} files to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
