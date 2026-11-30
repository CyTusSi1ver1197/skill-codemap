using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Basket.Api.Clients;
using EventBus.Messages;
using MassTransit;
using Microsoft.AspNetCore.Mvc;

namespace Basket.Api.Controllers;

[ApiController]
[Route("api/basket")]
public class BasketController : ControllerBase
{
    private readonly IPublishEndpoint _publish;
    private readonly IOrderingClient _ordering;

    public BasketController(IPublishEndpoint publish, IOrderingClient ordering)
    {
        _publish = publish;
        _ordering = ordering;
    }

    [HttpPost("checkout")]
    public async Task<IActionResult> Checkout(Guid buyerId, List<string> items)
    {
        await _publish.Publish(new BasketCheckedOutEvent(buyerId, items));
        return Accepted();
    }
}
