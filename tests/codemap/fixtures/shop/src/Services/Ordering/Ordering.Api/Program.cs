using Ordering.Application.Commands;
using Ordering.Domain;
using Ordering.Infrastructure;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddControllers();
builder.Services.AddScoped<IOrderRepository, OrderRepository>();
builder.Services.AddMediatR(cfg => cfg.RegisterServicesFromAssemblyContaining<CreateOrderCommand>());

var app = builder.Build();
app.MapControllers();
app.MapGet("/api/orders/health", () => "ok");
app.Run();
