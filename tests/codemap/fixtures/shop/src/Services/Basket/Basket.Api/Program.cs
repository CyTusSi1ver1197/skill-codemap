using System;
using Basket.Api.Clients;
using MassTransit;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddControllers();
builder.Services.AddHttpClient<IOrderingClient, OrderingClient>(c => c.BaseAddress = new Uri(builder.Configuration["Services:Ordering"]));
builder.Services.AddMassTransit(x => x.UsingInMemory());

var app = builder.Build();
app.MapControllers();
app.Run();
