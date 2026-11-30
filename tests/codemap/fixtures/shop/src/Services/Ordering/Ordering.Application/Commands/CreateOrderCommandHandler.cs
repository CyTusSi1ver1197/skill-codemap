using System;
using System.Threading;
using System.Threading.Tasks;
using MediatR;
using Ordering.Domain;

namespace Ordering.Application.Commands;

public class CreateOrderCommandHandler : IRequestHandler<CreateOrderCommand, Guid>
{
    private readonly IOrderRepository _repo;

    public CreateOrderCommandHandler(IOrderRepository repo)
    {
        _repo = repo;
    }

    public async Task<Guid> Handle(CreateOrderCommand request, CancellationToken cancellationToken)
    {
        var order = new Order();
        foreach (var item in request.Items)
        {
            order.AddItem(item);
        }
        await _repo.AddAsync(order);
        return order.Id;
    }
}
