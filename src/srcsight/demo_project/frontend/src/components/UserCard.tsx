import type { User } from "../api/client";

export function UserAvatar({ user }: { user: User }) {
  return <span className="avatar">{user.slug[0]}</span>;
}

export default function UserCard({ user }: { user: User }) {
  return <div className="card">{user.slug}</div>;
}
