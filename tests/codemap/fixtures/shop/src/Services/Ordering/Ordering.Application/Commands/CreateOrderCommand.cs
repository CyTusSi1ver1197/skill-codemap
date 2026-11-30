using System;
using System.Collections.Generic;
using MediatR;

namespace Ordering.Application.Commands;

public record CreateOrderCommand(Guid BuyerId, List<string> Items) : IRequest<Guid>;
