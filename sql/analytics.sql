-- Part A — Hand-written SQL analytics queries (Q1 to Q5)

-- Q1: Parlours with at least one collected order, ordered by revenue descending
SELECT
    p.id,
    p.name,
    COUNT(o.id) AS collected_orders,
    SUM(o.total_inr) AS collected_revenue_inr
FROM parlours p
INNER JOIN orders o ON o.parlour_id = p.id
WHERE o.status = 'collected'
GROUP BY p.id, p.name
ORDER BY collected_revenue_inr DESC;

-- Q2: Parlours whose collected revenue is greater than INR 20000
SELECT
    p.id,
    p.name,
    SUM(o.total_inr) AS collected_revenue_inr
FROM parlours p
INNER JOIN orders o ON o.parlour_id = p.id
WHERE o.status = 'collected'
GROUP BY p.id, p.name
HAVING SUM(o.total_inr) > 20000
ORDER BY collected_revenue_inr DESC;

-- Q3a: Parlours that have no order at all (COUNT(o.id) vs COUNT(*))
SELECT
    p.id,
    p.name,
    COUNT(o.id) AS count_order_id,
    COUNT(*) AS count_star
FROM parlours p
LEFT JOIN orders o ON o.parlour_id = p.id
WHERE o.id IS NULL
GROUP BY p.id, p.name;

-- Q3b: Products that appear in no order_items row
SELECT
    pr.id,
    pr.parlour_id,
    pr.name
FROM products pr
LEFT JOIN order_items oi ON oi.product_id = pr.id
WHERE oi.product_id IS NULL
ORDER BY pr.id;

-- Q4: Per customer (collected orders only), first five rows
SELECT
    u.id,
    u.full_name,
    COUNT(o.id) AS orders,
    SUM(o.total_inr) AS total_spent,
    ROUND(AVG(o.total_inr), 1) AS avg_order_value
FROM users u
INNER JOIN orders o ON o.customer_id = u.id
WHERE o.status = 'collected'
GROUP BY u.id, u.full_name
ORDER BY total_spent DESC, u.id ASC
LIMIT 5;

-- Q5: Units sold per product for collected orders, first three rows
SELECT
    pr.id,
    pr.name,
    SUM(oi.quantity) AS units_sold
FROM products pr
INNER JOIN order_items oi ON oi.product_id = pr.id
INNER JOIN orders o ON o.id = oi.order_id
WHERE o.status = 'collected'
GROUP BY pr.id, pr.name
ORDER BY units_sold DESC, pr.id ASC
LIMIT 3;
