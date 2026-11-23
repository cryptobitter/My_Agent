def main():
    try:
        num = int(input('Please enter a number: '))
        print(f'You entered: {num}')
    except ValueError:
        print('Invalid input. Please enter an integer.')

if __name__ == '__main__':
    main()
