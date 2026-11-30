import React, { useEffect } from 'react';

export default function OrderList({ id }) {
    useEffect(() => {
        fetch(`/ordering/api/orders/${id}`);
    }, [id]);
    return <ul className="orders"></ul>;
}
