import { redirect } from "next/navigation";

/** الرئيسية = المحادثة الذكية — مدخل بيان الفعلي (لا صفحة هبوط عرضية). */
export default function HomePage() {
  redirect("/chat");
}
