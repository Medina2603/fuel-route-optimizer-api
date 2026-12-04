# Fuel Route Optimizer API

Django API that takes a start and finish location within the USA and returns:

- the route (map geometry),
- the most cost-effective fuel stops along the route, given a maximum vehicle range of **500 miles**,
- the total fuel cost, assuming **10 miles per gallon**.

Fuel prices come from `data/fuel-prices.csv`. Routing uses a free map/routing API, called at most once or twice per request.

> Status: in progress.
