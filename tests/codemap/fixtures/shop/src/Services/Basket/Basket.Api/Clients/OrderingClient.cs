using System;
using System.Net.Http;
using System.Net.Http.Json;
using System.Threading.Tasks;

namespace Basket.Api.Clients;

public record OrderDto(Guid Id);

public interface IOrderingClient
{
    Task<OrderDto> GetOrder(Guid id);
}

public class OrderingClient(HttpClient http) : IOrderingClient
{
    private readonly HttpClient _http = http;

    public Task<OrderDto> GetOrder(Guid id)
    {
        return _http.GetFromJsonAsync<OrderDto>($"api/orders/{id}");
    }
}
