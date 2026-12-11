"use client";

import { useParams } from "next/navigation";
import SigningCeremony from "../../../components/SigningCeremony";

export default function SignPage() {
  const params = useParams();
  const token = params.token as string;

  return <SigningCeremony token={token} />;
}
