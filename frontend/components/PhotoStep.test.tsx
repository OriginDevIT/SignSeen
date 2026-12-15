// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import PhotoStep from "./PhotoStep";

const SIGNING_URL = "https://example.com/s/test-token";

type PhotoStepProps = React.ComponentProps<typeof PhotoStep>;

function renderStep(props: Partial<PhotoStepProps> = {}) {
  return render(
    <PhotoStep
      photoUrl={null}
      photoConsent={true}
      onConsentChange={vi.fn()}
      cameraOpen={false}
      onTakePhoto={vi.fn()}
      onCapturePhoto={vi.fn()}
      onRemovePhoto={vi.fn()}
      onCloseCamera={vi.fn()}
      signingUrl={SIGNING_URL}
      fieldsComplete={true}
      assentComplete={true}
      onSubmit={vi.fn()}
      submitStyle={{}}
      {...props}
    />
  );
}

describe("PhotoStep", () => {
  beforeEach(() => {
    vi.spyOn(window.HTMLVideoElement.prototype, "play").mockResolvedValue(
      undefined as never
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("shows the plain photo-processing and retention notice (#430)", () => {
    renderStep();
    expect(
      screen.getByText(/No facial recognition or other biometric analysis/)
    ).toBeTruthy();
    expect(
      screen.getByText(/stamped into the signed PDF delivered to the parties/)
    ).toBeTruthy();
    expect(
      screen.getByText(/kept for as long as that record is kept/)
    ).toBeTruthy();
    expect(
      screen.getByText(/already delivered cannot be recalled/)
    ).toBeTruthy();
  });

  it("offers skip when the photo is optional (default)", () => {
    renderStep();
    const submit = screen.getByRole("button", {
      name: "Skip photo & submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(false);
    expect(screen.getByRole("button", { name: "Take photo" })).toBeTruthy();
  });

  it("hides skip and blocks submit when the photo is required and missing", () => {
    renderStep({ photoRequired: true });
    expect(
      screen.queryByRole("button", { name: /Skip photo/ })
    ).toBeNull();
    const submit = screen.getByRole("button", {
      name: "Seal it - submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    expect(
      screen.getByText(/A witness photo is required before you can submit/)
    ).toBeTruthy();
    // Declining the required photo declines this signing path (#429).
    expect(
      screen.getByText(/Declining the photo means declining this signing path/)
    ).toBeTruthy();
  });

  it("names the sender who required the photo", () => {
    renderStep({ photoRequired: true, requiredBy: "boss@example.com" });
    expect(
      screen.getByText(/boss@example.com requires a witness photo/)
    ).toBeTruthy();
    expect(
      screen.getByText(/Declining the photo means declining this signing path/)
    ).toBeTruthy();
  });

  it("allows submit when the photo is required and attached", () => {
    renderStep({
      photoRequired: true,
      photoUrl: "data:image/jpeg;base64,fakephoto",
    });
    const submit = screen.getByRole("button", {
      name: "Seal it - submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(false);
    expect(
      screen.getByAltText("Witness photo preview")
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /Skip photo/ })
    ).toBeNull();
  });

  it("blocks submit while required document fields are incomplete", () => {
    renderStep({
      photoUrl: "data:image/jpeg;base64,fakephoto",
      fieldsComplete: false,
    });
    const submit = screen.getByRole("button", {
      name: "Seal it - submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
  });

  it("blocks submit when a photo is attached and consent is unchecked", () => {
    renderStep({
      photoUrl: "data:image/jpeg;base64,fakephoto",
      photoConsent: false,
    });
    const submit = screen.getByRole("button", {
      name: "Seal it - submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    expect(
      screen.getByText(/Check the consent box above to submit with your photo/)
    ).toBeTruthy();
  });

  it("re-enables submit when consent is checked again after a photo is attached", () => {
    const { rerender } = renderStep({
      photoUrl: "data:image/jpeg;base64,fakephoto",
      photoConsent: false,
    });
    const submit = screen.getByRole("button", {
      name: "Seal it - submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    rerender(
      <PhotoStep
        photoUrl="data:image/jpeg;base64,fakephoto"
        photoConsent={true}
        onConsentChange={vi.fn()}
        cameraOpen={false}
        onTakePhoto={vi.fn()}
        onCapturePhoto={vi.fn()}
        onCloseCamera={vi.fn()}
        signingUrl={SIGNING_URL}
        fieldsComplete={true}
        assentComplete={true}
      assentComplete={true}
        onSubmit={vi.fn()}
        submitStyle={{}}
      />
    );
    expect(submit.disabled).toBe(false);
  });

  it("disables Take photo until consent", () => {
    renderStep({ photoConsent: false });
    const take = screen.getByRole("button", {
      name: "Take photo",
    }) as HTMLButtonElement;
    expect(take.disabled).toBe(true);
  });

  it("opens the camera when Take photo is tapped", () => {
    const onTakePhoto = vi.fn();
    renderStep({ photoConsent: true, onTakePhoto });
    fireEvent.click(screen.getByRole("button", { name: "Take photo" }));
    expect(onTakePhoto).toHaveBeenCalledTimes(1);
  });

  it("shows a Remove photo button only once a photo is attached", () => {
    const { rerender } = renderStep();
    expect(
      screen.queryByRole("button", { name: "Remove photo" })
    ).toBeNull();

    const onRemovePhoto = vi.fn();
    rerender(
      <PhotoStep
        photoUrl="data:image/jpeg;base64,fakephoto"
        photoConsent={true}
        onConsentChange={vi.fn()}
        cameraOpen={false}
        onTakePhoto={vi.fn()}
        onCapturePhoto={vi.fn()}
        onRemovePhoto={onRemovePhoto}
        onCloseCamera={vi.fn()}
        signingUrl={SIGNING_URL}
        fieldsComplete={true}
        assentComplete={true}
      assentComplete={true}
        onSubmit={vi.fn()}
        submitStyle={{}}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    expect(onRemovePhoto).toHaveBeenCalledTimes(1);
    // Retake stays available alongside Remove.
    expect(screen.getByRole("button", { name: "Retake" })).toBeTruthy();
  });

  it("blocks submit until the pre-signing assent is complete (#429)", () => {
    renderStep({ assentComplete: false });
    const submit = screen.getByRole("button", {
      name: "Skip photo & submit",
    }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    expect(
      screen.getByText(/pre-signing assent, electronic-signing consent/)
    ).toBeTruthy();
  });

  it("opens the in-app camera when Take photo is tapped", async () => {
    const getUserMedia = vi.fn(async () => {
      const track = { stop: vi.fn() };
      return { getTracks: () => [track] } as unknown as MediaStream;
    });
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
    renderStep({ cameraOpen: true });
    expect(
      await screen.findByRole("button", { name: "Capture photo" })
    ).toBeTruthy();
  });
});
