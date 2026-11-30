using System;
using System.Collections.Generic;

namespace EventBus.Messages;

public record BasketCheckedOutEvent(Guid BuyerId, List<string> Items);
