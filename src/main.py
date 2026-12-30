from GoogleDriveController import GoogleDrive


if __name__ == "__main__":
    with GoogleDrive("Hello.txt") as drive:
        drive.write("Hello World", mode="w")
    with GoogleDrive() as drive:
        drive.download("Hello.txt", "Hello_World.txt")