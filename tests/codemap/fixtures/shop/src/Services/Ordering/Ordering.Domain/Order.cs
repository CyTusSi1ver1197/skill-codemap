using System;
using System.Collections.Generic;

namespace Ordering.Domain;

// class Fake {} must never become a node
public class Order
{
    public Guid Id { get; private set; } = Guid.NewGuid();
    public List<OrderItem> Items { get; } = new List<OrderItem>();

    public void AddItem(string product)
    {
        AddItem(product, 1);
    }

    public void AddItem(string product, int quantity)
    {
        Items.Add(new OrderItem(product, quantity));
    }
}

public record OrderItem(string Product, int Quantity);
