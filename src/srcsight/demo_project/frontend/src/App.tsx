import { useUsers } from "@/hooks/useUsers";
import { createOrder } from "@/api/client";
import UserCard from "./components/UserCard";
import { formatDate } from "./utils/format";

export default function App() {
  const users = useUsers();
  return (
    <main>
      <p>Today is {formatDate(new Date())}</p>
      {users.map((u) => <UserCard key={u.id} user={u} />)}
      <button onClick={() => createOrder(1999)}>Buy</button>
    </main>
  );
}
