using System.Threading.Tasks;
using EventBus.Messages;
using MassTransit;
using MediatR;
using Ordering.Application.Commands;

namespace Ordering.Application.IntegrationEvents;

public class BasketCheckedOutConsumer : IConsumer<BasketCheckedOutEvent>
{
    private readonly IMediator _mediator;

    public BasketCheckedOutConsumer(IMediator mediator)
    {
        _mediator = mediator;
    }

    public async Task Consume(ConsumeContext<BasketCheckedOutEvent> ctx)
    {
        await _mediator.Send(new CreateOrderCommand(ctx.Message.BuyerId, ctx.Message.Items));
    }
}
