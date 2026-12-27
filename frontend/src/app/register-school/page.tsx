import React from "react";
import type { Metadata } from "next";
import SchoolSelfRegistrationWizard from "@/components/public/SchoolSelfRegistrationWizard";

export const metadata: Metadata = {
  title: "تسجيل منشأة تعليمية جديدة | Register Educational Institution",
  description:
    "سجّل منشأتك التعليمية (مدرسة، جامعة، معهد تدريبي، مجموعة تعليمية، أو روضة) وأطلق نظامك التعليمي المعزول على edu-ye.online.",
};

export default function RegisterSchoolPage() {
  return <SchoolSelfRegistrationWizard />;
}
