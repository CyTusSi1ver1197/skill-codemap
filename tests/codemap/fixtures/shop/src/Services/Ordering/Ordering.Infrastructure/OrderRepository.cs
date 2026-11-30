using System.Collections.Generic;
using System.Threading.Tasks;
using Ordering.Domain;

namespace Ordering.Infrastructure;

public class OrderRepository : IOrderRepository
{
    private readonly List<Order> _orders = new();

    public Task AddAsync(Order order)
    {
        _orders.Add(order);
        return Task.CompletedTask;
    }
}
