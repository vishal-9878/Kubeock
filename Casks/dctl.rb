cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.25"
  sha256 arm:   "c80b6583d9fd77e9d4de2e60926a0764c732901ea8ba9bd07704767a8d2658c6",
         intel: "e77efce03fceb1fa492b1a361601ca3083aaeb3b2c93eae2c7f7b71f4e20184e"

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
