import axios from "axios";

const BASE = import.meta.env.VITE_API_URL;

export interface User { id: number; slug: string }

export async function listUsers(): Promise<User[]> {
  const res = await fetch(`${BASE}/api/users`);
  return res.json();
}

export async function getUser(id: number): Promise<User> {
  return (await axios.get(`${BASE}/api/users/${id}`)).data;
}

export async function createOrder(totalCents: number) {
  return fetch(`${BASE}/api/orders?total_cents=${totalCents}`, { method: "POST" });
}

export async function listOrders() {
  return (await axios.get(`${BASE}/api/orders`)).data;
}
