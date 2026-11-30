# Use MassTransit

Status: accepted.

## Context

Services need asynchronous messages between Basket and Ordering.

## Decision

Publish `BasketCheckedOutEvent` from Basket and handle checkout in Ordering through
`CreateOrderCommandHandler`. The Ordering API host is configured in
[Program.cs](../../src/Services/Ordering/Ordering.Api/Program.cs).

## Consequences

Each service owns its own message contracts.
