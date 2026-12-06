const example = document.querySelector("[data-payment-example]");
const count = example.querySelector("#example-count");
const ordered = Number(count.max);
const unitPrice = Number(example.dataset.unitPrice);
const agreedCount = example.querySelector("[data-agreed-count]");
const payable = example.querySelector("[data-payable]");
const returned = example.querySelector("[data-returned]");
const cartons = example.querySelectorAll(".landing-cartons span");
const controls = example.querySelector(".landing-adjustment");
const decrease = example.querySelector("[data-count-down]");
const increase = example.querySelector("[data-count-up]");

function updateSettlement() {
  const accepted = count.valueAsNumber;
  agreedCount.textContent = `${accepted} of ${ordered}`;
  count.setAttribute("aria-valuetext", `${accepted} of ${ordered} cartons`);
  payable.textContent = `${accepted * unitPrice} DH`;
  returned.textContent = `${(ordered - accepted) * unitPrice} DH`;
  cartons.forEach((carton, index) => carton.classList.toggle("is-counted", index < accepted));
  decrease.setAttribute("aria-disabled", accepted === Number(count.min));
  increase.setAttribute("aria-disabled", accepted === ordered);
}

decrease.addEventListener("click", () => {
  count.stepDown();
  updateSettlement();
});
increase.addEventListener("click", () => {
  count.stepUp();
  updateSettlement();
});
count.addEventListener("input", updateSettlement);
updateSettlement();
controls.disabled = false;
