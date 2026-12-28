import os
import customtkinter as ctk
from tkinter import messagebox, filedialog
import datetime


class ARIAStudio(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("ARIA Studio")
        self.geometry("800x600")

        # Directory to save generated files
        self.download_directory = "downloads"
        if not os.path.exists(self.download_directory):
            os.makedirs(self.download_directory)

        # Create a frame for the input section
        self.input_frame = ctk.CTkFrame(self)
        self.input_frame.pack(pady=20, padx=20, fill="both", expand=True)
        self.input_frame.grid_columnconfigure(0, weight=1)

        # Text box for user input
        self.text_box = ctk.CTkEntry(self.input_frame)
        self.text_box.grid(row=0, column=0, padx=10, pady=10, sticky="ew")

        # Mic button (placeholder functionality)
        self.mic_button = ctk.CTkButton(self.input_frame, text="Mic", width=60, command=self.record_voice)
        self.mic_button.grid(row=0, column=1, padx=5, pady=10)

        # Send button
        self.send_button = ctk.CTkButton(self.input_frame, text="Send", width=60, command=self.process_input)
        self.send_button.grid(row=0, column=2, padx=5, pady=10)

        # File upload button
        self.file_upload_button = ctk.CTkButton(self.input_frame, text="📎", width=40, command=self.upload_file)
        self.file_upload_button.grid(row=0, column=3, padx=5, pady=10)

        # Stop button (placeholder functionality)
        self.stop_button = ctk.CTkButton(self.input_frame, text="⏹", width=40, command=self.stop_processing)
        self.stop_button.grid(row=0, column=4, padx=5, pady=10)

        # Download button
        self.download_button = ctk.CTkButton(self.input_frame, text="Download", width=80, command=self.download_file)
        self.download_button.grid(row=0, column=5, padx=5, pady=10)

        # Integrate button (wires up integrate_new_capability)
        self.integrate_button = ctk.CTkButton(self.input_frame, text="Integrate", width=80, command=self.integrate_new_capability)
        self.integrate_button.grid(row=0, column=6, padx=5, pady=10)

        # Initialize a variable to store the path of the generated file
        self.generated_file_path = None

    def record_voice(self):
        messagebox.showinfo("Mic", "Recording voice... (Placeholder)")

    def process_input(self):
        user_input = self.text_box.get()

        if "generate python script" in user_input:
            response_code = (
                "# This is a sample Python script generated from ARIA\n\n"
                "def main():\n"
                f"    print('Processed input: {user_input}')\n\n"
                "if __name__ == '__main__':\n"
                "    main()"
            )
            file_extension = ".py"
        elif "generate image" in user_input:
            response_code = self.generate_image()
            file_extension = ".jpg"
        elif "generate video" in user_input:
            # Video generation is stubbed for now — no file produced.
            self.generate_video()
            return
        else:
            response_code = f"# Unsupported request: {user_input}"
            file_extension = ".txt"

        # Save the generated content to a file
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"generated_file_{timestamp}{file_extension}"
        self.generated_file_path = os.path.join(self.download_directory, filename)

        with open(self.generated_file_path, "wb") as file:
            if isinstance(response_code, str):
                file.write(response_code.encode("utf-8"))
            else:
                file.write(response_code)

        messagebox.showinfo("Response", f"File generated and saved: {filename}")

    def generate_image(self):
        # Simple placeholder image generator
        import io
        from PIL import Image

        img = Image.new("RGB", (100, 100), color="red")
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format="JPEG")
        return img_byte_arr.getvalue()

    def generate_video(self):
        # TODO: implement real video generation later.
        messagebox.showinfo("Video", "Video generation isn't ready yet — coming later.")
        return None

    def upload_file(self):
        file_path = filedialog.askopenfilename()
        if file_path:
            print(f"File uploaded: {file_path}")
            messagebox.showinfo("Upload", f"Uploaded: {os.path.basename(file_path)}")

    def stop_processing(self):
        messagebox.showinfo("Stop", "Processing stopped... (Placeholder)")

    def download_file(self):
        if self.generated_file_path and os.path.exists(self.generated_file_path):
            save_path = filedialog.asksaveasfilename(
                defaultextension=os.path.splitext(os.path.basename(self.generated_file_path))[1],
                initialfile=os.path.basename(self.generated_file_path),
                initialdir=self.download_directory,
            )
            if save_path:
                with open(self.generated_file_path, "rb") as src, open(save_path, "wb") as dst:
                    dst.write(src.read())
                messagebox.showinfo("Download", f"File downloaded to: {save_path}")
        else:
            messagebox.showerror("Error", "No generated file available for download.")

    def integrate_new_capability(self):
        capability_code = self.text_box.get().strip()
        if not capability_code:
            messagebox.showwarning("Integration", "Nothing in the text box to integrate.")
            return
        confirm = messagebox.askyesno(
            "Integration",
            "This appends the text box contents to ARIA_Downloadable_Files.py as code. Continue?",
        )
        if not confirm:
            return
        with open("ARIA_Downloadable_Files.py", "a") as file:
            file.write("\n\n" + capability_code)
        messagebox.showinfo("Integration", "New capability added to ARIA_Downloadable_Files.py")


if __name__ == "__main__":
    app = ARIAStudio()
    app.mainloop()
