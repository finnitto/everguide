const questions = [
  "Who will collect and care for the person, and where will they be kept?",
  "Can family and friends visit, and are there any conditions or costs?",
  "What is included in the written estimate, and which third-party or additional fees might apply?",
  "Can you accommodate our cultural, religious or accessibility needs?",
  "Can we provide our own items or make some arrangements ourselves?",
];
export default function QuestionsToAsk() {
  return <><details className="provider-questions"><summary>Questions you may want to ask</summary>
    <p>You can ask these questions before making a decision. Choose the ones that matter to you.</p>
    <ul>{questions.map(question => <li key={question}>{question}</li>)}</ul>
  </details><div className="print-questions"><h3>Questions you may want to ask</h3><ul>{questions.map(question => <li key={question}>{question}</li>)}</ul></div></>;
}
