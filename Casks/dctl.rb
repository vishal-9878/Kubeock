cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.12"
  sha256 arm:   "1a1e5892db3351d611e2a77d9796fe8faf883fbbb0ef6b0b7c960157deb1de1c",
         intel: "da8bb09451e5b198ffe6f3603b2c13650f2ba4e0dc7a965b87e3f22b4917ff1c"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
