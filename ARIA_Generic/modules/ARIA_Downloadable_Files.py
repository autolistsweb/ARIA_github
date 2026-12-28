import os
import customtkinter as ctk
from tkinter import messagebox, filedialog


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

        # Initialize a variable to store the path of the generated file
        self.generated_file_path = None

    def record_voice(self):
        messagebox.showinfo("Mic", "Recording voice... (Placeholder)")

    def process_input(self):
        user_input = self.text_box.get()
        response_code = (
            "# This is a sample Python script generated from ARIA\n\n"
            "def main():\n"
            f"    print('Processed input: {user_input}')\n\n"
            "if __name__ == '__main__':\n"
            "    main()"
        )

        # Save the generated code to a file
        self.generated_file_path = os.path.join(self.download_directory, "generated_script.py")
        with open(self.generated_file_path, "w") as file:
            file.write(response_code)

        messagebox.showinfo("Response", "Script generated and saved.")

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
                defaultextension=".py",
                initialfile=os.path.basename(self.generated_file_path),
                initialdir=self.download_directory,
            )
            if save_path:
                with open(self.generated_file_path, "rb") as src, open(save_path, "wb") as dst:
                    dst.write(src.read())
                messagebox.showinfo("Download", f"File downloaded to: {save_path}")
        else:
            messagebox.showerror("Error", "No generated file available for download.")


if __name__ == "__main__":
    app = ARIAStudio()
    app.mainloop()
